"""Local AES-256-GCM encryption and versioned packet serialization."""
from dataclasses import dataclass
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


KEY_SIZE = 32
NONCE_SIZE = 12
TAG_SIZE = 16
SESSION_ID_SIZE = 4
PACKET_VERSION = 1
_PACKET_FIELDS = {"version", "session_id", "nonce", "ciphertext", "tag"}


@dataclass(frozen=True)
class GcmPacket:
    """Immutable AES-GCM packet associated with one board session.

    Args:
        session_id: Nonzero uint32 session ID used as associated data.
        nonce: Fresh 12-byte GCM nonce.
        ciphertext: Encrypted UTF-8 bytes without the appended tag.
        tag: 16-byte GCM authentication tag.
    """

    session_id: int
    nonce: bytes
    ciphertext: bytes
    tag: bytes

    def __post_init__(self) -> None:
        if (isinstance(self.session_id, bool) or
                not isinstance(self.session_id, int) or
                not 1 <= self.session_id <= 0xFFFFFFFF):
            raise ValueError("session_id must be a nonzero uint32 integer")
        if not isinstance(self.nonce, bytes) or len(self.nonce) != NONCE_SIZE:
            raise ValueError("nonce must be exactly 12 bytes")
        if not isinstance(self.ciphertext, bytes):
            raise ValueError("ciphertext must be bytes")
        if not isinstance(self.tag, bytes) or len(self.tag) != TAG_SIZE:
            raise ValueError("tag must be exactly 16 bytes")

    def to_json(self) -> str:
        """Serialize this packet as version 1 JSON with lowercase hex bytes."""
        return json.dumps({
            "version": PACKET_VERSION,
            "session_id": self.session_id,
            "nonce": self.nonce.hex(),
            "ciphertext": self.ciphertext.hex(),
            "tag": self.tag.hex(),
        }, separators=(",", ":"))

    @classmethod
    def from_json(cls, value: str) -> "GcmPacket":
        """Parse and validate a version 1 JSON packet.

        Args:
            value: JSON text containing exactly the documented packet fields.

        Raises:
            ValueError: If JSON, field types, version, or encoded lengths are invalid.
        """
        if not isinstance(value, str):
            raise ValueError("packet JSON must be text")
        try:
            document = json.loads(value)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("invalid packet JSON") from exc
        if not isinstance(document, dict) or set(document) != _PACKET_FIELDS:
            raise ValueError("packet JSON must contain exactly the version 1 fields")
        version = document["version"]
        session_id = document["session_id"]
        if isinstance(version, bool) or not isinstance(version, int) or version != PACKET_VERSION:
            raise ValueError("unsupported packet version")
        if isinstance(session_id, bool) or not isinstance(session_id, int):
            raise ValueError("session_id must be an integer")
        encoded = {}
        for name in ("nonce", "ciphertext", "tag"):
            item = document[name]
            if not isinstance(item, str):
                raise ValueError(f"{name} must be a hex string")
            try:
                encoded[name] = bytes.fromhex(item)
            except ValueError as exc:
                raise ValueError(f"{name} must be a hex string") from exc
            if encoded[name].hex() != item.lower():
                raise ValueError(f"{name} must contain complete hex bytes")
        return cls(session_id, encoded["nonce"], encoded["ciphertext"], encoded["tag"])


def encrypt_message(key: bytes, message: str, session_id: int) -> GcmPacket:
    """Encrypt UTF-8 text with AES-256-GCM and session-ID associated data.

    Args:
        key: Exactly 32 shared-secret bytes returned by board Decaps.
        message: Text captured by the controller at Start.
        session_id: Nonzero uint32 board session ID used as associated data.

    Returns:
        Packet with ciphertext and authentication tag stored separately.
    """
    _validate_key(key)
    if not isinstance(message, str):
        raise TypeError("message must be text")
    _validate_session_id(session_id)
    nonce = secrets.token_bytes(NONCE_SIZE)
    combined = AESGCM(key).encrypt(nonce, message.encode("utf-8"),
                                   session_id.to_bytes(SESSION_ID_SIZE, "little"))
    return GcmPacket(session_id, nonce, combined[:-TAG_SIZE], combined[-TAG_SIZE:])


def decrypt_message(key: bytes, packet: GcmPacket) -> str:
    """Authenticate and decrypt a packet, returning UTF-8 text only on success.

    Args:
        key: Exactly 32 shared-secret bytes returned by board Decaps.
        packet: Validated packet carrying the session-bound associated data.

    Raises:
        InvalidTag: If the key, nonce, ciphertext, tag, or session ID is wrong.
        ValueError: If the key or packet shape is invalid.
        UnicodeDecodeError: If authenticated plaintext is not valid UTF-8.
    """
    _validate_key(key)
    if not isinstance(packet, GcmPacket):
        raise ValueError("packet must be a GcmPacket")
    plaintext = AESGCM(key).decrypt(
        packet.nonce, packet.ciphertext + packet.tag,
        packet.session_id.to_bytes(SESSION_ID_SIZE, "little"))
    return plaintext.decode("utf-8")


def _validate_key(key: bytes) -> None:
    if not isinstance(key, bytes) or len(key) != KEY_SIZE:
        raise ValueError("AES-256 key must be exactly 32 bytes")


def _validate_session_id(session_id: int) -> None:
    if (isinstance(session_id, bool) or not isinstance(session_id, int) or
            not 1 <= session_id <= 0xFFFFFFFF):
        raise ValueError("session_id must be a nonzero uint32 integer")


__all__ = ["GcmPacket", "encrypt_message", "decrypt_message", "InvalidTag"]
