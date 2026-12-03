"""Length-prefixed JSON messages exchanged by Node A and Node B over TCP."""
import json
import socket
import struct
import time

from aes_service import GcmPacket

PEER_VERSION = 1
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
    TYPE_CIPHERTEXT: {"version", "type", "session_id", "ciphertext"},
    TYPE_AES_PACKET: {"version", "type", "session_id", "packet"},
    TYPE_RESULT: {"version", "type", "session_id", "status"},
}


class PeerError(Exception):
    """Peer connection, framing, or message validation failure."""


def validate_port(value: int) -> int:
    """Return a valid TCP port number.

    Args:
        value: Candidate port in the range 0 through 65535.

    Returns:
        The unchanged port.

    Raises:
        ValueError: If the value is not a valid port.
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
    """Send the Node A public key.

    Args:
        sock: Connected TCP socket.
        session_id: Nonzero uint32 board session identifier.
        public_key: Exact 1184-byte public key.
    """
    _send(sock, TYPE_PUBLIC_KEY, session_id, public_key=public_key.hex())


def send_ciphertext(sock: socket.socket, session_id: int, ciphertext: bytes) -> None:
    """Send the Node B KEM ciphertext.

    Args:
        sock: Connected TCP socket.
        session_id: Session identifier received with the public key.
        ciphertext: Exact 1088-byte KEM ciphertext.
    """
    _send(sock, TYPE_CIPHERTEXT, session_id, ciphertext=ciphertext.hex())


def send_packet(sock: socket.socket, packet: GcmPacket) -> None:
    """Send one AES-256-GCM packet.

    Args:
        sock: Connected TCP socket.
        packet: Immutable packet whose session identifier is also sent.

    Raises:
        PeerError: If the encrypted message exceeds 64 KiB or sending fails.
    """
    if len(packet.ciphertext) > MAX_MESSAGE_BYTES:
        raise PeerError("message exceeds 65536 UTF-8 bytes")
    _send(sock, TYPE_AES_PACKET, packet.session_id, packet=json.loads(packet.to_json()))


def send_result(sock: socket.socket, session_id: int, status: str) -> None:
    """Send the Node B decryption outcome.

    Args:
        sock: Connected TCP socket.
        session_id: Session identifier of the processed packet.
        status: One of ``RESULT_STATUSES``.
    """
    _send(sock, TYPE_RESULT, session_id, status=status)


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
    """Receive and validate one complete message.

    Args:
        sock: Connected TCP socket.
        kind: Required message type.
        session_id: Required session identifier, or None for the first message.
        timeout_s: Absolute deadline in seconds for the complete message.

    Returns:
        Tuple of session identifier and value. The value is bytes for keys and
        ciphertexts, GcmPacket for packets, and text for results.

    Raises:
        PeerError: If the message is late, malformed, or out of sequence.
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
        return _hex_bytes(document["ciphertext"], CIPHERTEXT_BYTES, "ciphertext")
    if kind == TYPE_RESULT:
        if document["status"] not in RESULT_STATUSES:
            raise PeerError("unknown result status")
        return document["status"]
    try:
        packet = GcmPacket.from_json(json.dumps(document["packet"]))
    except ValueError as exc:
        raise PeerError(f"invalid AES packet: {exc}") from exc
    if packet.session_id != session_id or len(packet.ciphertext) > MAX_MESSAGE_BYTES:
        raise PeerError("AES packet does not match the session or is too large")
    return packet


def close_socket(sock: socket.socket | None) -> None:
    """Shut down and close a socket while ignoring cleanup failures.

    Args:
        sock: Socket to close, or None.
    """
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
