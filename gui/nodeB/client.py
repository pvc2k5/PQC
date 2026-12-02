"""Node B board client: Encaps over the UART framing shared with Node A."""
from dataclasses import dataclass, field
from pathlib import Path
import secrets
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / 'nodeA'))
import board_client
from aes_service import GcmPacket, decrypt_message  # noqa: F401  (re-exported)
from board_client import BoardClient, BoardError

COMMAND_ENCAPS = 0x05
PUBLIC_KEY_SIZE = 1184
CIPHERTEXT_SIZE = 1088
SHARED_SECRET_SIZE = 32
MESSAGE_SIZE = 32
MAX_PACKET_FILE = 1 << 20
board_client.STATUS_NAMES.setdefault(0x08, 'INVALID_PK')


@dataclass(frozen=True)
class EncapsResult:
    """Ciphertext for Node A and the local shared secret."""
    ciphertext: bytes
    shared_secret: bytes = field(repr=False)
    ticks: int = 0
    ticks_hz: int = 0

    @property
    def board_ms(self):
        """Encaps time measured on the board, or None without a timer."""
        return self.ticks * 1000 / self.ticks_hz if self.ticks_hz else None


class NodeBClient(BoardClient):
    """UART connection to the Node B firmware."""

    def connect(self) -> None:
        # Node B has no key session, so only PING is needed.
        super().connect(reset_session=False)

    def encaps(self, public_key: bytes, message: bytes | None = None) -> EncapsResult:
        """Encapsulate to a 1184-byte key; message is for test vectors only."""
        if not isinstance(public_key, bytes) or len(public_key) != PUBLIC_KEY_SIZE:
            raise ValueError('public key must be exactly 1184 bytes')
        if message is None:
            message = secrets.token_bytes(MESSAGE_SIZE)
        if not isinstance(message, bytes) or len(message) != MESSAGE_SIZE:
            raise ValueError('message must be exactly 32 bytes')
        with self._request_lock:
            body = self._request(COMMAND_ENCAPS, public_key + message)
            if len(body) != CIPHERTEXT_SIZE + SHARED_SECRET_SIZE + 8:
                self._fail('ENCAPS response has an invalid length')
        tail = CIPHERTEXT_SIZE + SHARED_SECRET_SIZE
        return EncapsResult(body[:CIPHERTEXT_SIZE], body[CIPHERTEXT_SIZE:tail],
                            int.from_bytes(body[tail:tail + 4], 'little'),
                            int.from_bytes(body[tail + 4:], 'little'))


def read_public_key(path) -> bytes:
    data = Path(path).read_bytes()
    if len(data) != PUBLIC_KEY_SIZE:
        raise ValueError('pk.bin must be exactly 1184 bytes')
    return data


def decrypt_file(path, shared_secret: bytes) -> str:
    """Authenticate and decrypt a packet exported by Node A."""
    path = Path(path)
    if path.stat().st_size > MAX_PACKET_FILE:
        raise ValueError('packet file is too large')
    return decrypt_message(shared_secret, GcmPacket.from_json(path.read_text(encoding='utf-8')))
