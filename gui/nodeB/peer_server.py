"""Node B TCP server: public key, Encaps, AES packet, and result."""
import socket
import threading
from typing import Callable

import client  # noqa: F401  (adds gui/nodeA to the module search path)
import peer_protocol as peer
from cryptography.exceptions import InvalidTag
from aes_service import decrypt_message

ACCEPT_POLL_S = 0.25


class PeerServer:
    """Serve one Node A connection at a time.

    Args:
        encaps: Callable taking a 1184-byte public key and returning an
            EncapsResult. It raises an exception on board failure.
        emit: Thread-safe callable receiving an event name and keyword values.
        host: Local listen address.
        port: Local TCP port, or zero to select a free port.
        timeout_s: Deadline in seconds for each received message.
    """

    def __init__(self, encaps: Callable, emit: Callable, host: str = "127.0.0.1",
                 port: int = peer.DEFAULT_PEER_PORT, timeout_s: float = peer.PEER_TIMEOUT_S):
        self._encaps = encaps
        self._emit = emit
        self._timeout_s = timeout_s
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._connection = None
        self._thread = None
        peer.validate_port(port)
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self._listener.bind((host, port))
            self._listener.listen(1)
            self._listener.settimeout(ACCEPT_POLL_S)
        except OSError:
            self._listener.close()
            raise
        self.address = self._listener.getsockname()

    def start(self) -> None:
        """Start accepting connections and return immediately."""
        self._thread = threading.Thread(target=self._run, name="nodeb-peer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop accepting and close the active connection without waiting."""
        self._stop.set()
        with self._lock:
            connection = self._connection
        peer.close_socket(connection)

    def join(self, timeout_s: float) -> bool:
        """Wait for the server thread.

        Args:
            timeout_s: Maximum wait in seconds.

        Returns:
            True when the thread is no longer running.
        """
        if self._thread is not None:
            self._thread.join(timeout_s)
        return self._thread is None or not self._thread.is_alive()

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    connection, address = self._listener.accept()
                except TimeoutError:
                    continue
                self._serve(connection, address[0])
        except OSError as exc:
            if not self._stop.is_set():
                self._emit("error", message=str(exc))
        finally:
            self._listener.close()
            self._emit("stopped")

    def _serve(self, connection: socket.socket, source: str) -> None:
        with self._lock:
            self._connection = connection
        try:
            if not self._stop.is_set():
                self._exchange(connection, source)
        except Exception as exc:
            if not self._stop.is_set():
                self._emit("error", message=str(exc) or type(exc).__name__)
        finally:
            with self._lock:
                self._connection = None
            peer.close_socket(connection)

    def _exchange(self, connection: socket.socket, source: str) -> None:
        session_id, public_key = peer.receive(connection, peer.TYPE_PUBLIC_KEY,
                                              timeout_s=self._timeout_s)
        self._emit("public_key", session_id=session_id, source=source)
        result = self._encaps(public_key)
        self._emit("encaps", session_id=session_id, board_ms=result.board_ms)
        peer.send_ciphertext(connection, session_id, result.ciphertext)
        _, packet = peer.receive(connection, peer.TYPE_AES_PACKET, session_id, self._timeout_s)
        try:
            text = decrypt_message(result.shared_secret, packet)
        except (InvalidTag, UnicodeDecodeError):
            peer.send_result(connection, session_id, peer.STATUS_REJECTED)
            self._emit("rejected", session_id=session_id)
            return
        self._emit("plaintext", session_id=session_id, text=text)
        peer.send_result(connection, session_id, peer.STATUS_VERIFIED)
        self._emit("acknowledged", session_id=session_id)
