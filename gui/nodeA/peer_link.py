"""Node A side of the TCP exchange, run off the Tk thread."""
from dataclasses import dataclass
import queue
import socket
import threading

import peer_protocol as peer
from aes_service import GcmPacket


@dataclass(frozen=True)
class PeerEvent:
    """Immutable event for the UI thread.

    Args:
        kind: ``ciphertext``, ``result``, or ``error``.
        session_id: Board session that owns the event.
        value: Ciphertext bytes, result status, or safe error text.
    """
    kind: str
    session_id: int
    value: object


class PeerLink:
    """Exchange one session with Node B. Create a new link for each session.

    Args:
        host: Node B address.
        port: Node B TCP port.
        session_id: Nonzero board session identifier.
        public_key: Exact 1184-byte public key.
        packet_timeout_s: Maximum wait in seconds for local Decaps and AES.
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
        """Start the exchange and return immediately."""
        threading.Thread(target=self._run, name="nodea-peer", daemon=True).start()

    def send_packet(self, packet: GcmPacket) -> None:
        """Queue the AES packet produced after Decaps.

        Args:
            packet: Immutable packet for this session.
        """
        self._packets.put(packet)

    def cancel(self) -> None:
        """Close the connection and suppress later events."""
        with self._lock:
            self._cancelled = True
            sock, self._socket = self._socket, None
        self._packets.put(None)
        peer.close_socket(sock)

    def poll_events(self) -> list[PeerEvent]:
        """Return events queued since the previous call, or none after cancel."""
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
            _, ciphertext = peer.receive(sock, peer.TYPE_CIPHERTEXT, self._session_id)
            self._publish("ciphertext", ciphertext)
            packet = self._packets.get(timeout=self._packet_timeout_s)
            if packet is None:
                return
            peer.send_packet(sock, packet)
            _, status = peer.receive(sock, peer.TYPE_RESULT, self._session_id)
            self._publish("result", status)
        except queue.Empty:
            self._publish("error", "local Decaps did not finish in time")
        except (peer.PeerError, OSError) as exc:
            self._publish("error", str(exc))
        finally:
            with self._lock:
                self._socket = None
            peer.close_socket(sock)
