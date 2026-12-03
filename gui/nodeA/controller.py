"""Asynchronous controller for the Node A serial workflow."""
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum
import hashlib
import queue
import secrets
import threading
from typing import Callable

from aes_service import encrypt_message
from board_client import CIPHERTEXT_SIZE, PUBLIC_KEY_SIZE, SEED_SIZE, SHARED_SECRET_SIZE, BoardClient


class WorkflowState(str, Enum):
    """Public workflow states reported to the user interface."""
    DISCONNECTED = "DISCONNECTED"
    READY = "READY"
    KEYGEN_RUNNING = "KEYGEN_RUNNING"
    WAITING_FOR_CIPHERTEXT = "WAITING_FOR_CIPHERTEXT"
    DECAPS_RUNNING = "DECAPS_RUNNING"
    COMPLETE = "COMPLETE"
    ERROR = "ERROR"


@dataclass(frozen=True)
class UiEvent:
    """Immutable event published for consumption by the UI thread.

    Args:
        kind: Event name such as ``state`` or ``keygen_complete``.
        payload: Immutable state or result payload that contains no secret key bytes.
        generation: Local workflow generation that produced this event.
    """
    kind: str
    payload: object
    generation: int = 0


@dataclass(frozen=True)
class StatePayload:
    """Current workflow state and a safe message for display.

    Args:
        state: Current controller workflow state.
        message: Secret-free status text suitable for display.
    """
    state: WorkflowState
    message: str


@dataclass(frozen=True)
class ConnectedPayload:
    """Connection parameters after the asynchronous handshake succeeds.

    Args:
        port: Serial port name used by the connection.
        baudrate: UART speed in bits per second.
    """
    port: str
    baudrate: int


@dataclass(frozen=True)
class KeygenPayload:
    """Board session ID and immutable public key after successful KeyGen.

    Args:
        session_id: Nonzero board-issued uint32 session identifier.
        public_key: Exact 1184-byte immutable ML-KEM-768 public key.
    """
    session_id: int
    public_key: bytes


@dataclass(frozen=True)
class SessionPayload:
    """Board session ID associated with a completed Decaps operation.

    Args:
        session_id: Nonzero board-issued uint32 session identifier.
    """
    session_id: int


@dataclass(frozen=True)
class EncryptedPayload:
    """Session ID and immutable packet returned by local AES-GCM encryption.

    Args:
        session_id: Board session identifier used by the encryptor.
        packet: Immutable AES-GCM packet associated with this session.
    """
    session_id: int
    packet: object
    fingerprint: str = ""
    shared_secret: bytes = field(default=b"", repr=False)


@dataclass(frozen=True)
class ErrorPayload:
    """Safe error message suitable for the UI event log.

    Args:
        message: Description that excludes seed and shared-secret bytes.
    """
    message: str


def _immutable_packet(value: object) -> bool:
    if isinstance(value, (bytes, str, int, float, bool, type(None))):
        return True
    if isinstance(value, tuple):
        return all(_immutable_packet(item) for item in value)
    if isinstance(value, frozenset):
        return all(_immutable_packet(item) for item in value)
    if is_dataclass(value):
        params = getattr(type(value), "__dataclass_params__", None)
        return bool(params and params.frozen) and all(
            _immutable_packet(getattr(value, item.name)) for item in fields(value)
        )
    return False


class NodeAController:
    """Own asynchronous serial operations and publish secret-free UI events.

    Args:
        board_factory: Factory called with ``port`` and ``baudrate`` keyword
            arguments. It returns an object implementing BoardClient methods.
        seed_provider: Callable returning random bytes for a requested length.
        encryptor: Optional callback accepting shared key, message and session.
            When omitted, AES-256-GCM encryption is used. It must return an
            immutable packet. Once admitted, it may finish after disconnect or
            shutdown, but its stale result is discarded.
    """

    def __init__(self, board_factory: Callable = BoardClient,
                 seed_provider: Callable[[int], bytes] = secrets.token_bytes,
                 encryptor: Callable[[bytes, str, int], object] | None = None):
        self._board_factory = board_factory
        self._seed_provider = seed_provider
        self._encryptor = encryptor if encryptor is not None else encrypt_message
        self._work: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._worker_loop,
                                        name="nodea-serial", daemon=True)
        self._events: queue.SimpleQueue[tuple[int, UiEvent]] = queue.SimpleQueue()
        self._lock = threading.RLock()
        self._admission_lock = threading.Lock()
        self._state = WorkflowState.DISCONNECTED
        self._generation = 0
        self._client = None
        self._session_id = None
        self._public_key = None
        self._message = None
        self._completed_session_id = None
        self._closed = False
        self._worker.start()

    @property
    def generation(self) -> int:
        """Return the current local workflow generation for stale-result checks."""
        with self._lock:
            return self._generation

    @property
    def state(self) -> WorkflowState:
        """Return the current workflow state without blocking on UART work."""
        with self._lock:
            return self._state

    @property
    def public_key(self) -> bytes | None:
        """Return the active immutable public key, or None without a session."""
        with self._lock:
            return self._public_key

    @property
    def session_id(self) -> int | None:
        """Return the board session ID associated with the active public key."""
        with self._lock:
            return self._session_id

    def connect(self, port: str, baudrate: int = 115200) -> None:
        """Queue a connection and return before the serial handshake completes.

        Args:
            port: Serial port name, such as ``COM10``.
            baudrate: UART speed in bits per second.

        Raises:
            ValueError: If the port or baud rate is invalid.
            RuntimeError: If shutdown has started or a UART operation is active.

        The UI must wait for a READY state event before calling ``start``.
        Existing clients are closed by the serialized worker before a replacement
        connection is opened.
        """
        if not isinstance(port, str) or not port.strip():
            raise ValueError("port must be nonempty")
        if isinstance(baudrate, bool) or not isinstance(baudrate, int) or baudrate <= 0:
            raise ValueError("baudrate must be a positive integer")
        with self._admission_lock:
            with self._lock:
                self._ensure_open()
                if self._state in (WorkflowState.KEYGEN_RUNNING, WorkflowState.DECAPS_RUNNING):
                    raise RuntimeError("controller is busy")
                self._generation += 1
                generation = self._generation
                old_client = self._client
                self._client = None
                self._clear_workflow_locked()
                self._set_state_locked(WorkflowState.DISCONNECTED, "Connecting")
            if old_client is not None:
                self._submit(self._close_worker, old_client)
            self._submit(self._connect_worker, generation, port.strip(), baudrate)

    def disconnect(self) -> None:
        """Invalidate the current workflow and queue transport closure.

        This method returns without waiting for UART I/O or client shutdown.
        Any queued replacement connection follows the serialized close.
        """
        with self._admission_lock:
            with self._lock:
                if self._closed:
                    return
                self._generation += 1
                old_client = self._client
                self._client = None
                self._clear_workflow_locked()
                self._set_state_locked(WorkflowState.DISCONNECTED, "Disconnected")
            if old_client is not None:
                self._submit(self._close_worker, old_client)

    def start(self, message: str) -> None:
        """Snapshot text and queue seed generation and KeyGen.

        Args:
            message: Exact Unicode string snapshot to associate with this key.

        Raises:
            TypeError: If message is not a string.
            RuntimeError: If the controller is not READY or is shut down.

        The operation is asynchronous. Results arrive through ``poll_events``.
        """
        if not isinstance(message, str):
            raise TypeError("message must be text")
        with self._lock:
            self._ensure_open()
            if self._state is not WorkflowState.READY:
                raise RuntimeError("controller is busy or not ready")
            if self._client is None:
                raise RuntimeError("controller is not connected")
            self._generation += 1
            generation = self._generation
            client = self._client
            self._session_id = None
            self._public_key = None
            self._message = message
            self._completed_session_id = None
            self._set_state_locked(WorkflowState.KEYGEN_RUNNING, "Generating key pair")
        self._submit(self._keygen_worker, generation, client, message)

    def submit_ciphertext(self, session_id: int, ciphertext: bytes) -> None:
        """Queue Decaps for the active session and exact ciphertext bytes.

        Args:
            session_id: Nonzero board session ID associated with the public key.
            ciphertext: Immutable 1088-byte ML-KEM ciphertext.

        Raises:
            ValueError: If the session or ciphertext shape does not match.
            RuntimeError: If the controller is not awaiting ciphertext.

        The UART request runs on the serial worker and never blocks the caller.
        """
        if isinstance(session_id, bool) or not isinstance(session_id, int) or session_id <= 0:
            raise ValueError("session_id must identify the active session")
        if not isinstance(ciphertext, bytes) or len(ciphertext) != CIPHERTEXT_SIZE:
            raise ValueError("ciphertext must be exactly 1088 bytes")
        with self._lock:
            self._ensure_open()
            if self._state is not WorkflowState.WAITING_FOR_CIPHERTEXT:
                raise RuntimeError("controller is busy or not waiting for ciphertext")
            if session_id != self._session_id:
                raise ValueError("session_id does not match the active session")
            client = self._client
            generation = self._generation
            message = self._message
            self._set_state_locked(WorkflowState.DECAPS_RUNNING, "Decapsulating ciphertext")
        self._submit(self._decaps_worker, generation, client, session_id,
                     bytes(ciphertext), message)

    def finish_peer_exchange(self, session_id: int) -> bool:
        """Return to READY after the current local or peer exchange ends.

        Args:
            session_id: Board session whose peer connection has terminated.

        Returns:
            True when this call released the completed session.
        """
        with self._lock:
            if (self._closed or self._client is None or
                    self._state not in (WorkflowState.COMPLETE,
                                        WorkflowState.WAITING_FOR_CIPHERTEXT) or
                    self._completed_session_id != session_id):
                return False
            self._clear_workflow_locked()
            self._set_state_locked(WorkflowState.READY, "Ready for another message")
            return True

    def poll_events(self) -> list[UiEvent]:
        """Return queued immutable events for the current generation only.

        Returns:
            Events that are safe for the current UI workflow. Stale queued
            results from cancelled operations are discarded.
        """
        with self._lock:
            generation = self._generation
        result = []
        while True:
            try:
                event_generation, event = self._events.get_nowait()
                if event_generation == generation:
                    result.append(event)
            except queue.Empty:
                return result

    def _submit(self, function, *args) -> None:
        self._work.put((function, args))

    def _worker_loop(self) -> None:
        while True:
            job = self._work.get()
            if job is None:
                return
            function, args = job
            function(*args)

    def shutdown(self) -> None:
        """Invalidate work and begin bounded, nonblocking transport cleanup.

        An active UART call may finish in the daemon worker. The UI thread does
        not join that worker, and no later event or encryptor admission is valid.
        """
        with self._admission_lock, self._lock:
            if self._closed:
                return
            self._closed = True
            self._generation += 1
            client = self._client
            self._client = None
            self._clear_workflow_locked()
            self._state = WorkflowState.DISCONNECTED
        if client is not None:
            self._close_async(client)
        self._work.put(None)

    def _close_worker(self, client) -> None:
        try:
            client.close()
        except Exception:
            pass

    def _connect_worker(self, generation: int, port: str, baudrate: int) -> None:
        with self._lock:
            if not self._current_locked(generation):
                return
        client = None
        try:
            client = self._board_factory(port=port, baudrate=baudrate)
            client.connect()
            with self._lock:
                current = self._current_locked(generation)
                if current:
                    self._client = client
                    self._set_state_locked(WorkflowState.READY, "Connected")
                    self._publish_locked("connected", ConnectedPayload(port, baudrate))
            if not current:
                self._close_worker(client)
        except Exception as exc:
            if client is not None:
                self._close_worker(client)
            self._fail(generation, exc)

    def _keygen_worker(self, generation: int, client, message: str) -> None:
        try:
            with self._lock:
                if not self._current_locked(generation):
                    return
            seeds = self._seed_provider(SEED_SIZE)
            if not isinstance(seeds, bytes) or len(seeds) != SEED_SIZE:
                raise ValueError("seed provider must return exactly 64 bytes")
            with self._lock:
                if not self._current_locked(generation):
                    return
            result = client.keygen(bytes(seeds))
            if (isinstance(result.session_id, bool) or
                    not isinstance(result.session_id, int) or
                    not 1 <= result.session_id <= 0xFFFFFFFF):
                raise ValueError("board returned an invalid session ID")
            if not isinstance(result.public_key, bytes) or len(result.public_key) != PUBLIC_KEY_SIZE:
                raise ValueError("board returned an invalid public-key size")
            with self._lock:
                if not self._current_locked(generation):
                    return
                self._session_id = result.session_id
                self._completed_session_id = result.session_id
                self._public_key = bytes(result.public_key)
                self._message = message
                self._set_state_locked(WorkflowState.WAITING_FOR_CIPHERTEXT,
                                       "Key ready. Import matching ciphertext.")
                self._publish_locked("keygen_complete", KeygenPayload(
                    result.session_id, self._public_key))
        except Exception as exc:
            self._fail(generation, exc)

    def _decaps_worker(self, generation: int, client, session_id: int,
                       ciphertext: bytes, message: str) -> None:
        key = None
        try:
            with self._lock:
                if not self._current_locked(generation):
                    return
            key = client.decaps(session_id, ciphertext)
            if not isinstance(key, bytes) or len(key) != SHARED_SECRET_SIZE:
                raise ValueError("board returned an invalid shared-secret size")
            with self._lock:
                if not self._current_locked(generation):
                    return
            if not self._admit_encryptor(generation):
                return
            packet = self._encryptor(key, message, session_id)
            if not _immutable_packet(packet):
                raise ValueError("encryptor must return an immutable packet")
            with self._lock:
                if not self._current_locked(generation):
                    return
                self._clear_workflow_locked()
                self._completed_session_id = session_id
                self._generation += 1
                self._set_state_locked(WorkflowState.COMPLETE, "Local encryption completed")
                self._publish_locked("complete", EncryptedPayload(
                    session_id, packet, hashlib.sha256(key).hexdigest(), bytes(key)))
        except Exception as exc:
            self._fail(generation, exc)
        finally:
            key = None

    def _admit_encryptor(self, generation: int) -> bool:
        """Atomically admit encryption unless cancellation already won.

        The admission lock is released before the callback runs. Disconnect or
        shutdown after admission does not wait for the callback. Its result is
        discarded by the generation check when it returns.
        """
        with self._admission_lock:
            with self._lock:
                return self._current_locked(generation)

    def _fail(self, generation: int, error: Exception) -> None:
        with self._lock:
            if not self._current_locked(generation):
                return
            self._clear_workflow_locked()
            self._generation += 1
            self._set_state_locked(WorkflowState.ERROR, str(error) or type(error).__name__)
            self._publish_locked("error", ErrorPayload(str(error) or type(error).__name__))

    def _set_state_locked(self, state: WorkflowState, message: str) -> None:
        self._state = state
        self._publish_locked("state", StatePayload(state, message))

    def _publish_locked(self, kind: str, payload: object) -> None:
        self._events.put((self._generation, UiEvent(kind, payload, self._generation)))

    def _clear_workflow_locked(self) -> None:
        self._session_id = None
        self._public_key = None
        self._message = None
        self._completed_session_id = None

    def _current_locked(self, generation: int) -> bool:
        return not self._closed and generation == self._generation

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("controller is shut down")

    @staticmethod
    def _close_async(client) -> None:
        def close_client():
            try:
                client.close()
            except Exception:
                pass

        threading.Thread(target=close_client, name="nodea-close", daemon=True).start()
