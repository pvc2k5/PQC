"""Bản tin JSON có tiền tố độ dài, Node A và Node B trao đổi qua TCP."""
import json
import socket
import struct
import time

from aes_service import GcmPacket

PEER_VERSION = 2
DEFAULT_PEER_PORT = 8765
PEER_TIMEOUT_S = 30.0
CONNECT_TIMEOUT_S = 5.0
PUBLIC_KEY_BYTES = 1184
CIPHERTEXT_BYTES = 1088
MAX_MESSAGE_BYTES = 64 * 1024
MAX_FRAME_BYTES = 256 * 1024
MAX_SESSION_ID = 0xFFFFFFFF
MAX_TCP_PORT = 65535
LENGTH_PREFIX = struct.Struct("!I")

TYPE_PUBLIC_KEY = "public_key"
TYPE_CIPHERTEXT = "ciphertext"
TYPE_AES_PACKET = "aes_packet"
TYPE_RESULT = "result"
STATUS_VERIFIED = "verified"
STATUS_REJECTED = "rejected"
STATUS_ERROR = "error"
RESULT_STATUSES = (STATUS_VERIFIED, STATUS_REJECTED, STATUS_ERROR)

_FIELDS = {
    TYPE_PUBLIC_KEY: {"version", "type", "session_id", "public_key"},
    TYPE_CIPHERTEXT: {"version", "type", "session_id", "ciphertext", "fingerprint"},
    TYPE_AES_PACKET: {"version", "type", "session_id", "packet", "fingerprint"},
    TYPE_RESULT: {"version", "type", "session_id", "status", "fingerprint"},
}


class PeerError(Exception):
    """Lỗi kết nối, đóng khung hoặc kiểm tra bản tin."""


def validate_port(value: int) -> int:
    """Kiểm tra và trả về số cổng TCP hợp lệ.

    Args:
        value: Cổng cần kiểm tra, từ 0 đến 65535.

    Returns:
        Chính giá trị cổng đó.

    Raises:
        ValueError: Nếu giá trị không phải cổng hợp lệ.
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_TCP_PORT:
        raise ValueError("TCP port must be an integer from 0 to 65535")
    return value


def _hex_bytes(value: object, length: int, name: str) -> bytes:
    if not isinstance(value, str) or len(value) != 2 * length:
        raise PeerError(f"{name} must be {length} bytes of hex")
    try:
        data = bytes.fromhex(value)
    except ValueError as exc:
        raise PeerError(f"{name} must be hex") from exc
    if len(data) != length:
        raise PeerError(f"{name} must be {length} bytes of hex")
    return data


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PeerError("duplicate JSON field")
        result[key] = value
    return result


def _send(sock: socket.socket, kind: str, session_id: int, **fields) -> None:
    document = {"version": PEER_VERSION, "type": kind, "session_id": session_id, **fields}
    body = json.dumps(document, separators=(",", ":")).encode("ascii")
    if len(body) > MAX_FRAME_BYTES:
        raise PeerError("peer message is too large")
    try:
        sock.settimeout(PEER_TIMEOUT_S)
        sock.sendall(LENGTH_PREFIX.pack(len(body)) + body)
    except OSError as exc:
        raise PeerError(f"could not send to peer: {exc}") from exc


def send_public_key(sock: socket.socket, session_id: int, public_key: bytes) -> None:
    """Gửi khóa công khai của Node A.

    Args:
        sock: Socket TCP đã kết nối.
        session_id: Mã phiên uint32 của board, khác 0.
        public_key: Khóa công khai đúng 1184 byte.
    """
    _send(sock, TYPE_PUBLIC_KEY, session_id, public_key=public_key.hex())


def _validate_fingerprint(fingerprint: str) -> str:
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64 or
            any(character not in "0123456789abcdef" for character in fingerprint)):
        raise PeerError("fingerprint must be 64 lowercase hexadecimal characters")
    return fingerprint


def send_ciphertext(sock: socket.socket, session_id: int, ciphertext: bytes,
                    fingerprint: str) -> None:
    """Gửi ciphertext KEM của Node B.

    Args:
        sock: Socket TCP đã kết nối.
        session_id: Mã phiên nhận kèm khóa công khai.
        ciphertext: Ciphertext KEM đúng 1088 byte.
    """
    _send(sock, TYPE_CIPHERTEXT, session_id, ciphertext=ciphertext.hex(),
          fingerprint=_validate_fingerprint(fingerprint))


def send_packet(sock: socket.socket, packet: GcmPacket, fingerprint: str) -> None:
    """Gửi một gói AES-256-GCM.

    Args:
        sock: Socket TCP đã kết nối.
        packet: Gói tin không thay đổi được, mã phiên của gói được gửi kèm.

    Raises:
        PeerError: Nếu tin mã hóa vượt 64 KiB hoặc gửi thất bại.
    """
    if len(packet.ciphertext) > MAX_MESSAGE_BYTES:
        raise PeerError("message exceeds 65536 UTF-8 bytes")
    _send(sock, TYPE_AES_PACKET, packet.session_id, packet=json.loads(packet.to_json()),
          fingerprint=_validate_fingerprint(fingerprint))


def send_result(sock: socket.socket, session_id: int, status: str,
                fingerprint: str) -> None:
    """Gửi kết quả giải mã của Node B.

    Args:
        sock: Socket TCP đã kết nối.
        session_id: Mã phiên của gói vừa xử lý.
        status: Một trong các giá trị ``RESULT_STATUSES``.
    """
    _send(sock, TYPE_RESULT, session_id, status=status,
          fingerprint=_validate_fingerprint(fingerprint))


def _receive_exact(sock: socket.socket, size: int, deadline: float) -> bytes:
    data = bytearray()
    while len(data) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PeerError("peer did not respond in time")
        try:
            sock.settimeout(remaining)
            chunk = sock.recv(size - len(data))
        except TimeoutError as exc:
            raise PeerError("peer did not respond in time") from exc
        except OSError as exc:
            raise PeerError(f"peer connection failed: {exc}") from exc
        if not chunk:
            raise PeerError("peer closed the connection")
        data.extend(chunk)
    return bytes(data)


def receive(sock: socket.socket, kind: str, session_id: int | None = None,
            timeout_s: float = PEER_TIMEOUT_S):
    """Nhận và kiểm tra một bản tin hoàn chỉnh.

    Args:
        sock: Socket TCP đã kết nối.
        kind: Loại bản tin bắt buộc.
        session_id: Mã phiên bắt buộc, None với bản tin đầu tiên.
        timeout_s: Hạn chót (giây) cho toàn bộ bản tin.

    Returns:
        Bộ đôi mã phiên và giá trị. Giá trị là bytes với khóa và ciphertext,
        GcmPacket với gói AES, chuỗi với kết quả.

    Raises:
        PeerError: Nếu bản tin trễ, sai định dạng hoặc sai thứ tự.
    """
    deadline = time.monotonic() + timeout_s
    size = LENGTH_PREFIX.unpack(_receive_exact(sock, LENGTH_PREFIX.size, deadline))[0]
    if not 0 < size <= MAX_FRAME_BYTES:
        raise PeerError("invalid peer message length")
    body = _receive_exact(sock, size, deadline)
    try:
        document = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise PeerError("peer message is not valid JSON") from exc
    if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != PEER_VERSION:
        raise PeerError("unsupported peer message version")
    if document.get("type") != kind or set(document) != _FIELDS[kind]:
        raise PeerError(f"expected a {kind} message")
    received_id = document["session_id"]
    if type(received_id) is not int or not 1 <= received_id <= MAX_SESSION_ID:
        raise PeerError("invalid session identifier")
    if session_id is not None and received_id != session_id:
        raise PeerError("peer message belongs to another session")
    return received_id, _message_value(kind, document, received_id)


def _message_value(kind: str, document: dict, session_id: int):
    if kind == TYPE_PUBLIC_KEY:
        return _hex_bytes(document["public_key"], PUBLIC_KEY_BYTES, "public key")
    if kind == TYPE_CIPHERTEXT:
        return (_hex_bytes(document["ciphertext"], CIPHERTEXT_BYTES, "ciphertext"),
                _validate_fingerprint(document["fingerprint"]))
    if kind == TYPE_RESULT:
        if document["status"] not in RESULT_STATUSES:
            raise PeerError("unknown result status")
        return document["status"], _validate_fingerprint(document["fingerprint"])
    fingerprint = _validate_fingerprint(document["fingerprint"])
    try:
        packet = GcmPacket.from_json(json.dumps(document["packet"]))
    except ValueError as exc:
        raise PeerError(f"invalid AES packet: {exc}") from exc
    if packet.session_id != session_id or len(packet.ciphertext) > MAX_MESSAGE_BYTES:
        raise PeerError("AES packet does not match the session or is too large")
    return packet, fingerprint


def close_socket(sock: socket.socket | None) -> None:
    """Ngắt và đóng socket, bỏ qua lỗi khi dọn dẹp.

    Args:
        sock: Socket cần đóng, hoặc None.
    """
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
