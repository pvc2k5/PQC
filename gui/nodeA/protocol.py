"""Bounded framing for the Node A binary UART protocol."""
from dataclasses import dataclass
import zlib

MAGIC = b"\xA5\x5A"
VERSION = 1
MAX_PAYLOAD = 1280
FRAME_OVERHEAD = 14
MAX_FRAME = MAX_PAYLOAD + FRAME_OVERHEAD


@dataclass(frozen=True)
class Frame:
    """Immutable frame fields before wire encoding.

    Args:
        command: Command byte in the range 0 through 255.
        request_id: Nonzero request identifier in the range 1 through 2**32-1.
        payload: Immutable payload bytes. Payloads are limited to 1280 bytes.
    """
    command: int
    request_id: int
    payload: bytes

    def __post_init__(self) -> None:
        """Reject mutable payloads so a frozen frame stays immutable.

        Raises:
            TypeError: If payload is not bytes.
        """
        if not isinstance(self.payload, bytes):
            raise TypeError("payload must be bytes")


def _validate(frame: Frame) -> None:
    if not isinstance(frame, Frame):
        raise TypeError("frame must be a Frame")
    if not isinstance(frame.command, int) or not 0 <= frame.command <= 255:
        raise ValueError("command must fit in one byte")
    if not isinstance(frame.request_id, int) or not 1 <= frame.request_id <= 0xFFFFFFFF:
        raise ValueError("request_id must be a nonzero uint32")
    if not isinstance(frame.payload, bytes):
        raise TypeError("payload must be bytes")
    if len(frame.payload) > MAX_PAYLOAD:
        raise ValueError("payload exceeds maximum")


def encode_frame(frame: Frame) -> bytes:
    """Encode one frame using version 1 and CRC-32/ISO-HDLC.

    Args:
        frame: Valid frame fields to serialize.

    Returns:
        Complete wire bytes, including magic and checksum.

    Raises:
        TypeError: If the frame or payload has the wrong type.
        ValueError: If a field is outside its wire-format range.
    """
    _validate(frame)
    body = bytes((VERSION, frame.command)) + frame.request_id.to_bytes(4, "little") + len(frame.payload).to_bytes(2, "little") + frame.payload
    return MAGIC + body + (zlib.crc32(body) & 0xFFFFFFFF).to_bytes(4, "little")


class FrameDecoder:
    """Incrementally decode fragmented UART reads with bounded storage.

    The owner applies the assembly deadline and invokes reset when it expires.
    """
    def __init__(self):
        self._buffer = bytearray()

    def reset(self) -> None:
        """Discard any partial or damaged candidate frame."""
        self._buffer.clear()

    def feed(self, data: bytes) -> list[Frame]:
        """Consume received bytes and return each complete valid frame.

        Args:
            data: Newly received bytes, possibly empty or containing fragments.

        Returns:
            Frames completed by this input. Invalid bytes are discarded and
            scanning resumes at the next magic sequence.

        Raises:
            TypeError: If data is not bytes.
        """
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        frames = []
        for byte in data:
            # At most one maximum-sized candidate is retained.
            if len(self._buffer) >= MAX_FRAME:
                del self._buffer[0]
            self._buffer.append(byte)
            while True:
                start = self._buffer.find(MAGIC)
                if start < 0:
                    keep = 1 if self._buffer[-1:] == MAGIC[:1] else 0
                    if keep:
                        self._buffer[:] = MAGIC[:1]
                    else:
                        self._buffer.clear()
                    break
                if start:
                    del self._buffer[:start]
                if len(self._buffer) < 10:
                    break
                length = int.from_bytes(self._buffer[8:10], "little")
                if self._buffer[2] != VERSION or length > MAX_PAYLOAD:
                    del self._buffer[0]
                    continue
                total = FRAME_OVERHEAD + length
                if len(self._buffer) < total:
                    break
                body = self._buffer[2:10 + length]
                crc = int.from_bytes(self._buffer[10 + length:14 + length], "little")
                if zlib.crc32(body) & 0xFFFFFFFF == crc:
                    command = self._buffer[3]
                    request_id = int.from_bytes(self._buffer[4:8], "little")
                    payload = bytes(self._buffer[10:10 + length])
                    if request_id:
                        frames.append(Frame(command, request_id, payload))
                    del self._buffer[:total]
                else:
                    del self._buffer[0]
        return frames
