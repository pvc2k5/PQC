"""Synchronous, deadline-bounded client for the Node A UART protocol."""
from dataclasses import dataclass
import math
import threading
import time
from typing import Callable

import serial

from protocol import Frame, FrameDecoder, encode_frame

COMMAND_PING = 0x01
COMMAND_KEYGEN = 0x02
COMMAND_DECAPS = 0x03
COMMAND_RESET_SESSION = 0x04
STATUS_NAMES = {
    0: "OK",
    1: "BAD_LENGTH",
    2: "NO_SESSION",
    3: "STALE_SESSION",
    4: "HW_ERROR",
    5: "TIMEOUT",
    6: "INVALID_SK",
    7: "UNSUPPORTED_COMMAND",
}
SEED_SIZE = 64
PUBLIC_KEY_SIZE = 1184
CIPHERTEXT_SIZE = 1088
SHARED_SECRET_SIZE = 32
UINT32_MAX = 0xFFFFFFFF
READ_CHUNK_SIZE = 1
READ_POLL_S = 0.1


class BoardError(Exception):
    """UART transport, protocol, or board application failure."""


@dataclass(frozen=True)
class KeygenResult:
    """Successful board key generation result.

    Args:
        session_id: Board-issued nonzero 32-bit session identifier.
        public_key: Immutable 1184-byte ML-KEM-768 public key.
    """

    session_id: int
    public_key: bytes


class BoardClient:
    """Own one UART connection and one optional active board session.

    Args:
        port: Serial port name, such as ``COM5``.
        baudrate: UART speed in bits per second.
        timeout_s: Absolute deadline in seconds for each request.
        transport_factory: Optional keyword-argument factory for a serial-like
            object. Its read and write methods must honor timeout attributes.
    """

    def __init__(self, port: str, baudrate: int = 115200,
                 timeout_s: float = 5.0, *,
                 transport_factory: Callable | None = None):
        if not isinstance(port, str) or not port:
            raise ValueError("port must be a nonempty string")
        if isinstance(baudrate, bool) or not isinstance(baudrate, int) or baudrate <= 0:
            raise ValueError("baudrate must be a positive integer")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        self.port = port
        self.baudrate = baudrate
        self.timeout_s = float(timeout_s)
        self._transport_factory = transport_factory or serial.Serial
        self._transport = None
        self._decoder = FrameDecoder()
        self._next_request_id = 1
        self._session_id = None
        self._request_lock = threading.RLock()

    def connect(self, *, reset_session: bool = True) -> None:
        """Open serial and verify firmware with PING then RESET_SESSION.

        Args:
            reset_session: When false, only PING is sent. RESET_SESSION makes
                the firmware soft-reset the PL accelerator over AXI, so a
                plain liveness check should not depend on the PL.

        Raises:
            BoardError: If opening the port or either handshake request fails.
        """
        with self._request_lock:
            self.close()
            self._next_request_id = 1
            try:
                self._transport = self._transport_factory(
                    port=self.port, baudrate=self.baudrate, timeout=0,
                    write_timeout=0)
                self._set_timeout(0.0)
                if hasattr(self._transport, "reset_input_buffer"):
                    self._transport.reset_input_buffer()
                version = self.ping()
                if version != 1:
                    raise BoardError(f"unsupported protocol version {version}")
                if reset_session:
                    try:
                        self.reset_session()
                    except BoardError as exc:
                        if "deadline" not in str(exc):
                            raise
                        raise BoardError(
                            "board answered PING but not RESET_SESSION; the "
                            "firmware is probably stuck on an AXI access to the "
                            "PL accelerator at 0x40000000 (PL held in reset or "
                            "not programmed). Re-download before retrying.") from exc
            except BoardError:
                self.close()
                raise
            except (serial.SerialException, OSError, ValueError) as exc:
                self.close()
                raise BoardError(f"serial connection failed: {exc}") from exc

    def close(self) -> None:
        """Close the UART and forget the current host-side session."""
        with self._request_lock:
            transport, self._transport = self._transport, None
            self._session_id = None
            self._decoder.reset()
            if transport is not None:
                try:
                    transport.close()
                except (serial.SerialException, OSError):
                    pass

    def ping(self) -> int:
        """Return the board's protocol version after a successful PING.

        Raises:
            BoardError: If the board is disconnected or its response is invalid.
        """
        with self._request_lock:
            payload = self._request(COMMAND_PING, b"")
            if len(payload) != 1:
                self._fail("PING response must contain one version byte")
            if payload[0] != 1:
                self._fail(f"unsupported protocol version {payload[0]}")
            return payload[0]

    def keygen(self, seeds: bytes) -> KeygenResult:
        """Generate a key pair from the supplied 64 seed bytes.

        Args:
            seeds: Exact ``d || z`` input, 64 bytes.

        Returns:
            Board-issued session ID and the 1184-byte public key.

        Raises:
            ValueError: If seeds are not exactly 64 immutable bytes.
            BoardError: If transport, framing, status, or response validation fails.
        """
        with self._request_lock:
            if not isinstance(seeds, bytes) or len(seeds) != SEED_SIZE:
                raise ValueError("seeds must be exactly 64 bytes")
            self._session_id = None
            payload = self._request(COMMAND_KEYGEN, seeds)
            if len(payload) != 4 + PUBLIC_KEY_SIZE:
                self._fail("KEYGEN response has an invalid length")
            session_id = int.from_bytes(payload[:4], "little")
            if session_id == 0:
                self._fail("KEYGEN response has a zero session ID")
            public_key = bytes(payload[4:])
            self._session_id = session_id
            return KeygenResult(session_id, public_key)

    def decaps(self, session_id: int, ciphertext: bytes) -> bytes:
        """Decapsulate one 1088-byte ciphertext for the active board session.

        Args:
            session_id: Board-issued session ID associated with ciphertext.
            ciphertext: Exact 1088-byte ML-KEM ciphertext.

        Returns:
            The 32-byte shared secret.

        Raises:
            ValueError: If the session ID or ciphertext has an invalid shape.
            BoardError: If the session is stale or the board request fails.
        """
        with self._request_lock:
            if isinstance(session_id, bool) or not isinstance(session_id, int) or not 1 <= session_id <= UINT32_MAX:
                raise ValueError("session_id must be a nonzero uint32")
            if not isinstance(ciphertext, bytes) or len(ciphertext) != CIPHERTEXT_SIZE:
                raise ValueError("ciphertext must be exactly 1088 bytes")
            if session_id != self._session_id:
                raise BoardError("session_id does not match the active session")
            payload = session_id.to_bytes(4, "little") + ciphertext
            result = self._request(COMMAND_DECAPS, payload)
            if len(result) != SHARED_SECRET_SIZE:
                self._fail("DECAPS response has an invalid length")
            return bytes(result)

    def reset_session(self) -> None:
        """Invalidate the board session and clear its host-side identifier.

        Raises:
            BoardError: If the board does not confirm the reset.
        """
        with self._request_lock:
            self._session_id = None
            response = self._request(COMMAND_RESET_SESSION, b"")
            if response:
                self._fail("RESET_SESSION response must be empty")

    def _set_timeout(self, remaining: float) -> None:
        self._transport.timeout = remaining
        self._transport.write_timeout = remaining

    def _set_read_timeout(self, remaining: float) -> None:
        """Bound one read without reconfiguring the port for every byte.

        Each assignment reconfigures a Windows COM port, which takes about
        10 ms on a CP210x. The caller still enforces the absolute deadline.

        Args:
            remaining: Seconds left before the request deadline.
        """
        value = min(remaining, READ_POLL_S)
        if self._transport.timeout != value:
            self._transport.timeout = value

    def _request(self, command: int, payload: bytes) -> bytes:
        with self._request_lock:
            return self._request_locked(command, payload)

    def _request_locked(self, command: int, payload: bytes) -> bytes:
        if self._transport is None:
            raise BoardError("board is not connected")
        request_id = self._next_request_id
        self._next_request_id = request_id + 1 if request_id < UINT32_MAX else 1
        wire = encode_frame(Frame(command, request_id, payload))
        deadline = time.monotonic() + self.timeout_s
        try:
            sent = 0
            while sent < len(wire):
                self._set_timeout(self._remaining(deadline))
                count = self._transport.write(wire[sent:])
                if not count:
                    raise BoardError("serial write made no progress")
                sent += count
                self._remaining(deadline)
            while True:
                self._set_read_timeout(self._remaining(deadline))
                data = self._transport.read(READ_CHUNK_SIZE)
                self._remaining(deadline)
                if not data:
                    continue
                for frame in self._decoder.feed(bytes(data)):
                    if frame.request_id != request_id or frame.command != (command | 0x80):
                        continue
                    if not frame.payload:
                        raise BoardError("response is missing its status byte")
                    status, body = frame.payload[0], frame.payload[1:]
                    if status != 0:
                        label = STATUS_NAMES.get(status, f"UNKNOWN_STATUS_{status}")
                        raise BoardError(f"board returned {label}")
                    return body
        except (serial.SerialException, OSError, TimeoutError) as exc:
            self._abort(f"serial I/O failed: {exc}", exc)
        except BoardError as exc:
            self.close()
            raise

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._abort("UART request deadline expired")
        return remaining

    def _fail(self, message: str) -> None:
        self.close()
        raise BoardError(message)

    def _abort(self, message: str, cause: Exception | None = None) -> None:
        self.close()
        error = BoardError(message)
        if cause is not None:
            raise error from cause
        raise error
