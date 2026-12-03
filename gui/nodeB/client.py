"""Client nói chuyện với board Node B: Encaps qua khung UART dùng chung với Node A."""
from dataclasses import dataclass, field
from pathlib import Path
import secrets
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / 'nodeA'))
import board_client
from aes_service import GcmPacket, decrypt_message  # noqa: F401  (cho module khác import lại)
from board_client import BoardClient, BoardError

COMMAND_ENCAPS = 0x05
PUBLIC_KEY_SIZE = 1184
CIPHERTEXT_SIZE = 1088
SHARED_SECRET_SIZE = 32
MESSAGE_SIZE = 32
MAX_PACKET_FILE = 1 << 20
POLL_SECONDS = 0.1
board_client.STATUS_NAMES.setdefault(0x08, 'INVALID_PK')


@dataclass(frozen=True)
class EncapsResult:
    """Ciphertext gửi cho Node A và khóa chung giữ tại máy này."""
    ciphertext: bytes
    shared_secret: bytes = field(repr=False)
    ticks: int = 0
    ticks_hz: int = 0

    @property
    def board_ms(self):
        """Thời gian Encaps đo trên board (ms), None nếu board không có bộ đếm."""
        return self.ticks * 1000 / self.ticks_hz if self.ticks_hz else None


class NodeBClient(BoardClient):
    """Kết nối UART tới firmware Node B."""

    def connect(self) -> None:
        # Node B không có phiên khóa nên chỉ cần PING.
        self._applied_timeout = None
        super().connect(reset_session=False)

    def _set_timeout(self, remaining: float) -> None:
        # BoardClient gọi hàm này trước mỗi byte. Mỗi lần gán là Windows cấu hình lại
        # cổng COM (khoảng 10 ms với CP210x) nên chỉ gán khi giá trị thay đổi.
        # Vòng lặp gửi nhận vẫn kiểm tra hạn chót của cả yêu cầu.
        value = min(remaining, POLL_SECONDS)
        if value != self._applied_timeout:
            self._transport.timeout = value
            self._transport.write_timeout = self.timeout_s
            self._applied_timeout = value

    @property
    def connected(self) -> bool:
        """Cho biết cổng nối tiếp có đang mở hay không."""
        return self._transport is not None

    def encaps(self, public_key: bytes, message: bytes | None = None) -> EncapsResult:
        """Encaps với khóa 1184 byte. message chỉ dùng khi chạy vector kiểm thử."""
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
    """Xác thực rồi giải mã gói tin Node A xuất ra."""
    path = Path(path)
    if path.stat().st_size > MAX_PACKET_FILE:
        raise ValueError('packet file is too large')
    return decrypt_message(shared_secret, GcmPacket.from_json(path.read_text(encoding='utf-8')))
