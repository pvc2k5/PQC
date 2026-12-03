"""Server TCP của Node B: khóa công khai, Encaps, gói AES và kết quả."""
import hashlib
import socket
import threading
from typing import Callable

import client  # noqa: F401  (thêm gui/nodeA vào đường dẫn tìm module)
import peer_protocol as peer
from cryptography.exceptions import InvalidTag
from aes_service import decrypt_message

ACCEPT_POLL_S = 0.25


class PeerServer:
    """Phục vụ lần lượt từng kết nối từ Node A.

    Args:
        encaps: Hàm nhận khóa công khai 1184 byte, trả về EncapsResult.
            Hàm ném ngoại lệ khi board lỗi.
        emit: Hàm an toàn đa luồng, nhận tên sự kiện và các giá trị kèm theo.
        host: Địa chỉ lắng nghe trên máy này.
        port: Cổng TCP, 0 để hệ điều hành tự chọn cổng trống.
        timeout_s: Hạn chót tính bằng giây cho mỗi bản tin nhận.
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
        """Bắt đầu nhận kết nối rồi trả về ngay."""
        self._thread = threading.Thread(target=self._run, name="nodeb-peer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Ngừng nhận và đóng kết nối hiện tại, không chờ."""
        self._stop.set()
        with self._lock:
            connection = self._connection
        peer.close_socket(connection)

    def join(self, timeout_s: float) -> bool:
        """Chờ luồng server kết thúc.

        Args:
            timeout_s: Thời gian chờ tối đa, tính bằng giây.

        Returns:
            True khi luồng không còn chạy.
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
        fingerprint = hashlib.sha256(result.shared_secret).hexdigest()
        self._emit("encaps", session_id=session_id, board_ms=result.board_ms,
                   fingerprint=fingerprint, shared_secret=bytes(result.shared_secret))
        peer.send_ciphertext(connection, session_id, result.ciphertext, fingerprint)
        _, payload = peer.receive(connection, peer.TYPE_AES_PACKET, session_id, self._timeout_s)
        packet, peer_fingerprint = payload
        if peer_fingerprint != fingerprint:
            peer.send_result(connection, session_id, peer.STATUS_REJECTED, fingerprint)
            self._emit("mismatch", session_id=session_id, fingerprint=fingerprint,
                       peer_fingerprint=peer_fingerprint)
            return
        try:
            text = decrypt_message(result.shared_secret, packet)
        except (InvalidTag, UnicodeDecodeError):
            peer.send_result(connection, session_id, peer.STATUS_REJECTED, fingerprint)
            self._emit("rejected", session_id=session_id, fingerprint=fingerprint,
                       peer_fingerprint=peer_fingerprint)
            return
        self._emit("plaintext", session_id=session_id, text=text)
        peer.send_result(connection, session_id, peer.STATUS_VERIFIED, fingerprint)
        self._emit("acknowledged", session_id=session_id, fingerprint=fingerprint,
                   peer_fingerprint=peer_fingerprint)
