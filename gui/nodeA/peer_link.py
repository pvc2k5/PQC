"""Phía Node A của trao đổi TCP, chạy ngoài luồng Tk."""
from dataclasses import dataclass
import queue
import socket
import threading

import peer_protocol as peer
from aes_service import GcmPacket


@dataclass(frozen=True)
class PeerEvent:
    """Sự kiện không thay đổi được, gửi cho luồng giao diện.

    Args:
        kind: ``ciphertext``, ``result`` hoặc ``error``.
        session_id: Phiên của board sinh ra sự kiện.
        value: Byte ciphertext, trạng thái kết quả hoặc nội dung lỗi không chứa bí mật.
    """
    kind: str
    session_id: int
    value: object


class PeerLink:
    """Trao đổi một phiên với Node B. Mỗi phiên tạo một đối tượng mới.

    Args:
        host: Địa chỉ Node B.
        port: Cổng TCP của Node B.
        session_id: Mã phiên của board, khác 0.
        public_key: Khóa công khai đúng 1184 byte.
        packet_timeout_s: Thời gian tối đa (giây) chờ Decaps và AES tại Node A.
    """

    def __init__(self, host: str, port: int, session_id: int, public_key: bytes,
                 packet_timeout_s: float = peer.PEER_TIMEOUT_S):
        if not isinstance(host, str) or not host.strip():
            raise ValueError("peer address must be nonempty")
        if peer.validate_port(port) == 0:
            raise ValueError("peer port must be nonzero")
        self._address = (host.strip(), port)
        self._session_id = session_id
        self._public_key = public_key
        self._packet_timeout_s = packet_timeout_s
        self._packets: queue.Queue = queue.Queue()
        self._events: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._socket = None
        self._cancelled = False

    def start(self) -> None:
        """Bắt đầu trao đổi rồi trả về ngay."""
        threading.Thread(target=self._run, name="nodea-peer", daemon=True).start()

    def send_packet(self, packet: GcmPacket, fingerprint: str) -> None:
        """Đưa gói AES tạo sau Decaps vào hàng đợi để gửi.

        Args:
            packet: Gói tin không thay đổi được của phiên này.
            fingerprint: SHA-256 fingerprint of the locally derived key.
        """
        self._packets.put((packet, fingerprint))

    def cancel(self) -> None:
        """Đóng kết nối và bỏ mọi sự kiện về sau."""
        with self._lock:
            self._cancelled = True
            sock, self._socket = self._socket, None
        self._packets.put(None)
        peer.close_socket(sock)

    def poll_events(self) -> list[PeerEvent]:
        """Trả các sự kiện mới từ lần gọi trước, rỗng nếu đã hủy."""
        result = []
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                return [] if self._cancelled else result
            result.append(event)

    def _publish(self, kind: str, value: object) -> None:
        if not self._cancelled:
            self._events.put(PeerEvent(kind, self._session_id, value))

    def _run(self) -> None:
        sock = None
        try:
            sock = socket.create_connection(self._address, peer.CONNECT_TIMEOUT_S)
            with self._lock:
                if self._cancelled:
                    return
                self._socket = sock
            peer.send_public_key(sock, self._session_id, self._public_key)
            _, payload = peer.receive(sock, peer.TYPE_CIPHERTEXT, self._session_id)
            ciphertext, fingerprint = payload
            self._publish("ciphertext", (ciphertext, fingerprint))
            packet = self._packets.get(timeout=self._packet_timeout_s)
            if packet is None:
                return
            packet, local_fingerprint = packet
            peer.send_packet(sock, packet, local_fingerprint)
            _, result = peer.receive(sock, peer.TYPE_RESULT, self._session_id)
            self._publish("result", result)
        except queue.Empty:
            self._publish("error", "local Decaps did not finish in time")
        except (peer.PeerError, OSError) as exc:
            self._publish("error", str(exc))
        finally:
            with self._lock:
                self._socket = None
            peer.close_socket(sock)
