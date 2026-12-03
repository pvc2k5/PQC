"""Tkinter interface for the Node A KeyGen and Decaps workflow."""
from pathlib import Path
from datetime import datetime
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from board_client import CIPHERTEXT_SIZE, PUBLIC_KEY_SIZE
from controller import (
    ConnectedPayload,
    EncryptedPayload,
    ErrorPayload,
    KeygenPayload,
    StatePayload,
    WorkflowState,
)
from aes_service import GcmPacket
from peer_link import PeerLink
from peer_protocol import DEFAULT_PEER_PORT, STATUS_VERIFIED

PEER_VERIFIED_TEXT = "Bên nhận đã giải mã và xác thực thành công"


class NodeAGui:
    """Build and manage the main application widgets on the Tk thread."""

    def __init__(self, root: tk.Tk, controller, poll_ms: int = 50):
        self.root = root
        self.controller = controller
        self.poll_ms = poll_ms
        self._closed = False
        self._poll_after_id = None
        self._session_id = None
        self._public_key = None
        self._encrypted_packet = None
        self._packet_session_id = None
        self._packet_generation = None
        self._packet_export_serial = 0
        self._packet_export_pending = False
        self._state = WorkflowState.DISCONNECTED
        self._file_results: queue.SimpleQueue = queue.SimpleQueue()
        self._packet_export_results: queue.SimpleQueue = queue.SimpleQueue()
        self._import_serial = 0
        self._import_pending = False
        self._peer_link = None
        self._active_session_id = None
        self._peer_fingerprint = None
        self._local_fingerprint = None
        self._debug_secret = None
        self._debug_secret_session = None
        self._build_widgets()
        self._update_controls()
        self.root.title("Node A ML-KEM-768")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._schedule_poll()

    def _build_widgets(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame = ttk.Frame(self.root, padding=12)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(4, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(frame, text="Serial port").grid(row=0, column=0, sticky="w")
        self.port_var = tk.StringVar(value="COM10")
        self.port_entry = ttk.Entry(frame, textvariable=self.port_var, width=14)
        self.port_entry.grid(row=0, column=1, sticky="w", padx=(8, 12))
        ttk.Label(frame, text="Baud").grid(row=0, column=2, sticky="e")
        self.baud_var = tk.StringVar(value="115200")
        self.baud_entry = ttk.Entry(frame, textvariable=self.baud_var, width=10)
        self.baud_entry.grid(row=0, column=3, sticky="w", padx=(8, 12))
        self.connect_button = ttk.Button(frame, text="Connect", command=self._connect)
        self.connect_button.grid(row=0, column=4, padx=(0, 6))
        self.disconnect_button = ttk.Button(frame, text="Disconnect",
                                            command=self.controller.disconnect,
                                            state="disabled")
        self.disconnect_button.grid(row=0, column=5)

        ttk.Label(frame, text="Message").grid(row=1, column=0, sticky="nw", pady=(12, 4))
        self.message_text = tk.Text(frame, height=4, wrap="word", undo=True)
        self.message_text.grid(row=1, column=1, columnspan=5, sticky="ew", pady=(12, 4))
        self.start_button = ttk.Button(frame, text="Start KeyGen", command=self._start)
        self.start_button.grid(row=2, column=1, sticky="w", pady=(4, 10))
        self.export_button = ttk.Button(frame, text="Export public key",
                                        command=self._export_public_key,
                                        state="disabled")
        self.export_button.grid(row=2, column=2, sticky="w", pady=(4, 10))
        self.import_button = ttk.Button(frame, text="Import ciphertext",
                                        command=self._import_ciphertext,
                                        state="disabled")
        self.import_button.grid(row=2, column=3, sticky="w", pady=(4, 10))
        self.export_aes_button = ttk.Button(
            frame, text="Export AES packet", command=self._export_aes_packet,
            state="disabled")
        self.export_aes_button.grid(row=2, column=4, sticky="w", pady=(4, 10))

        self._build_peer_widgets(frame)
        ttk.Label(frame, text="Status").grid(row=3, column=0, sticky="nw")
        self.status_var = tk.StringVar(value="Disconnected")
        ttk.Label(frame, textvariable=self.status_var, wraplength=520).grid(
            row=3, column=1, columnspan=5, sticky="w")
        ttk.Label(frame, text="AES result").grid(row=4, column=0, sticky="nw", pady=(8, 4))
        self.aes_result = tk.Text(frame, height=3, state="disabled", wrap="word")
        self.aes_result.grid(row=4, column=1, columnspan=5, sticky="nsew", pady=(8, 4))
        ttk.Label(frame, text="Event log").grid(row=5, column=0, sticky="nw", pady=(8, 4))
        self.event_log = tk.Text(frame, height=8, state="disabled", wrap="word")
        self.event_log.grid(row=5, column=1, columnspan=5, sticky="nsew", pady=(8, 4))

    def _build_peer_widgets(self, parent: ttk.Frame) -> None:
        """Add the optional TCP peer settings.

        Args:
            parent: Frame that owns the new row.
        """
        row = ttk.Frame(parent)
        row.grid(row=6, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.use_peer_var = tk.BooleanVar(value=False)
        self.peer_check = ttk.Checkbutton(row, text="Send to Node B over TCP",
                                          variable=self.use_peer_var)
        self.peer_check.pack(side="left")
        ttk.Label(row, text="Address").pack(side="left", padx=(12, 4))
        self.peer_host_var = tk.StringVar(value="127.0.0.1")
        self.peer_host_entry = ttk.Entry(row, textvariable=self.peer_host_var, width=18)
        self.peer_host_entry.pack(side="left")
        ttk.Label(row, text="Port").pack(side="left", padx=(12, 4))
        self.peer_port_var = tk.StringVar(value=str(DEFAULT_PEER_PORT))
        self.peer_port_entry = ttk.Entry(row, textvariable=self.peer_port_var, width=7)
        self.peer_port_entry.pack(side="left")
        self.debug_secret_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Show derived key (debug)",
                        variable=self.debug_secret_var,
                        command=self._update_debug_secret).pack(side="left", padx=(12, 0))
        self.debug_secret_label = ttk.Label(parent, text="Debug logs can decrypt this session")
        self.debug_secret_label.grid(row=7, column=1, columnspan=5, sticky="w")
        self.debug_secret_label.grid_remove()

    def _start_peer(self, session_id: int, public_key: bytes) -> None:
        """Start a TCP exchange when the operator enabled it.

        Args:
            session_id: Board session identifier of the new key pair.
            public_key: Exact 1184-byte public key.
        """
        self._cancel_peer()
        if not self.use_peer_var.get():
            return
        try:
            link = PeerLink(self.peer_host_var.get(), int(self.peer_port_var.get()),
                            session_id, public_key)
        except ValueError as exc:
            self._status_error(f"Node B connection not started: {exc}")
            self._finish_session(session_id)
            return
        self._peer_link = link
        link.start()
        self._active_session_id = session_id
        self._append_log("Sending public key to Node B", session_id)

    def _cancel_peer(self) -> None:
        """Drop the active TCP exchange."""
        link, self._peer_link = self._peer_link, None
        if link is not None:
            link.cancel()

    def _drain_peer_events(self) -> None:
        """Apply peer results on the Tk thread."""
        link = self._peer_link
        for event in link.poll_events() if link is not None else []:
            if event.kind == "ciphertext":
                ciphertext, fingerprint = event.value
                self._peer_fingerprint = fingerprint
                self._append_log(f"Ciphertext received; Node B fingerprint {fingerprint}",
                                 event.session_id)
                try:
                    self.controller.submit_ciphertext(event.session_id, ciphertext)
                except (ValueError, RuntimeError) as exc:
                    self._status_error(str(exc))
                    self._cancel_peer()
                    return
            elif event.kind == "result":
                status, remote_fingerprint = event.value
                match = remote_fingerprint == getattr(self, "_local_fingerprint", None)
                self._append_log(
                    f"Shared-secret fingerprint {'MATCH' if match else 'MISMATCH'} "
                    f"(Node B {remote_fingerprint})", event.session_id)
                self._show_peer_result(status, match)
                self._cancel_peer()
                self._finish_session(event.session_id)
                return
            else:
                self._status_error(f"Node B connection failed: {event.value}", event.session_id)
                self._cancel_peer()
                self._finish_session(event.session_id)
                return

    def _show_peer_result(self, status: str, fingerprint_match: bool = True) -> None:
        """Show the outcome reported by Node B.

        Args:
            status: Validated result status from the peer protocol.
        """
        if status == STATUS_VERIFIED and fingerprint_match:
            self._set_aes_result(PEER_VERIFIED_TEXT)
            self.status_var.set(PEER_VERIFIED_TEXT)
            self._append_log(PEER_VERIFIED_TEXT, self._active_session_id)
        elif not fingerprint_match:
            self._status_error("Node B shared-secret fingerprint mismatch",
                               self._active_session_id)
        else:
            self._status_error(f"Node B did not accept the packet ({status})",
                               self._active_session_id)

    def _finish_session(self, session_id: int) -> None:
        """Release Send after the matching peer exchange has terminated."""
        finish = getattr(self.controller, "finish_peer_exchange", None)
        if finish is not None:
            finish(session_id)
        self._active_session_id = None
        self._clear_debug_secret()
        self._update_controls()

    def _update_debug_secret(self) -> None:
        if (self.debug_secret_var.get() and self._debug_secret is not None and
                self._debug_secret_session == self._active_session_id):
            self.debug_secret_label.configure(
                text=f"WARNING: debug logs can decrypt this session. Derived key: "
                     f"{self._debug_secret.hex()}")
            self.debug_secret_label.grid()
        else:
            self._clear_debug_secret()

    def _clear_debug_secret(self) -> None:
        self._debug_secret = None
        self._debug_secret_session = None
        self.debug_secret_label.configure(text="Debug logs can decrypt this session")
        self.debug_secret_label.grid_remove()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None
        self._cancel_peer()
        self.controller.shutdown()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _schedule_poll(self) -> None:
        if not self._closed:
            self._poll_after_id = self.root.after(self.poll_ms, self._poll)

    def _poll(self) -> None:
        self._poll_after_id = None
        if self._closed:
            return
        self._drain_file_results()
        for event in self.controller.poll_events():
            self._handle_event(event)
        self._drain_peer_events()
        self._schedule_poll()

    def _handle_event(self, event) -> None:
        current_generation = getattr(self.controller, "generation", event.generation)
        if event.generation != current_generation:
            return
        payload = event.payload
        if event.kind == "state" and isinstance(payload, StatePayload):
            self._state = payload.state
            if payload.state in (WorkflowState.DISCONNECTED, WorkflowState.ERROR,
                                 WorkflowState.KEYGEN_RUNNING):
                self._cancel_peer()
                self._active_session_id = None
                self._local_fingerprint = None
                self._peer_fingerprint = None
                self._clear_debug_secret()
                self._session_id = None
                self._public_key = None
                self._clear_encrypted_packet()
                self._set_aes_result("")
                self._import_serial += 1
                self._import_pending = False
            self.status_var.set(payload.message)
            self._update_controls()
            self._append_log(payload.message)
        elif event.kind == "connected" and isinstance(payload, ConnectedPayload):
            self.status_var.set(f"Connected to {payload.port} at {payload.baudrate} baud")
            self._append_log(f"Connected to {payload.port}")
        elif event.kind == "keygen_complete" and isinstance(payload, KeygenPayload):
            self._session_id = payload.session_id
            self._active_session_id = payload.session_id
            self._peer_fingerprint = None
            self._local_fingerprint = None
            self._public_key = bytes(payload.public_key)
            self._append_log(f"KeyGen completed", payload.session_id)
            self._start_peer(payload.session_id, self._public_key)
            self._update_controls()
        elif event.kind == "complete" and isinstance(payload, EncryptedPayload):
            self._session_id = None
            self._public_key = None
            if (isinstance(payload.packet, GcmPacket) and
                    payload.packet.session_id == payload.session_id):
                self._encrypted_packet = payload.packet
                self._packet_session_id = payload.session_id
                self._packet_generation = event.generation
            else:
                self._clear_encrypted_packet()
            self._set_aes_result(
                f"AES-256-GCM packet ready for session {payload.session_id}; "
                "the peer must verify its tag to confirm decryption.")
            self._local_fingerprint = payload.fingerprint
            self._append_log(
                f"Local AES-256-GCM encryption completed; shared-secret fingerprint "
                f"{payload.fingerprint}", payload.session_id)
            if self.debug_secret_var.get() and len(payload.shared_secret) == 32:
                self._debug_secret = bytes(payload.shared_secret)
                self._debug_secret_session = payload.session_id
                self._update_debug_secret()
            if self._peer_link is not None and self._encrypted_packet is not None:
                self._peer_link.send_packet(self._encrypted_packet, payload.fingerprint)
                self._append_log("AES packet queued for Node B", payload.session_id)
            elif self.use_peer_var.get():
                self._finish_session(payload.session_id)
            self._update_controls()
        elif event.kind == "error" and isinstance(payload, ErrorPayload):
            self._session_id = None
            self._public_key = None
            self._set_aes_result("")
            self._status_error(payload.message)
            self._update_controls()

    def _connect(self) -> None:
        try:
            baudrate = int(self.baud_var.get())
            self.controller.connect(self.port_var.get(), baudrate)
            self.status_var.set("Connecting")
            self._append_log(f"Connecting to {self.port_var.get()}")
        except (ValueError, RuntimeError) as exc:
            self._status_error(str(exc))

    def _start(self) -> None:
        try:
            message = self.message_text.get("1.0", "end-1c")
            self.controller.start(message)
        except (ValueError, RuntimeError) as exc:
            self._status_error(str(exc))

    def _export_public_key(self) -> None:
        if self._public_key is None or len(self._public_key) != PUBLIC_KEY_SIZE:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export public key", defaultextension=".bin",
            filetypes=(("Binary files", "*.bin"), ("All files", "*.*")))
        if not path:
            return
        try:
            Path(path).write_bytes(self._public_key)
            self._append_log("Public key exported")
            self.status_var.set("Public key exported")
        except OSError as exc:
            self._status_error(f"Could not export public key: {exc}")

    def _export_aes_packet(self) -> None:
        """Choose a destination and write the current version 1 packet off Tk."""
        packet = self._encrypted_packet
        session_id = self._packet_session_id
        generation = self._packet_generation
        if not isinstance(packet, GcmPacket) or session_id is None or generation is None:
            return
        if self._packet_export_pending:
            self._status_error("An AES packet export is already in progress")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export AES-GCM packet", defaultextension=".json",
            filetypes=(("JSON files", "*.json"), ("All files", "*.*")))
        if not path:
            return
        current_generation = getattr(self.controller, "generation", None)
        if (packet is not self._encrypted_packet or
                session_id != self._packet_session_id or
                generation != self._packet_generation or
                generation != current_generation):
            self._status_error("AES packet export canceled because the workflow changed")
            self._update_controls()
            return
        self._packet_export_serial += 1
        export_id = self._packet_export_serial
        self._packet_export_pending = True
        self.status_var.set("Exporting AES-GCM packet")
        self._update_controls()
        worker = threading.Thread(
            target=self._write_aes_packet_worker,
            args=(export_id, generation, session_id, path, packet),
            name="nodea-aes-export", daemon=True)
        worker.start()

    def _write_aes_packet_worker(self, export_id: int, generation: int,
                                 session_id: int, path: str,
                                 packet: GcmPacket) -> None:
        """Write one immutable packet snapshot and return a UI-thread result.

        Args:
            export_id: Identifier retained until this physical write completes.
            generation: Workflow generation associated with the packet.
            session_id: Session associated with the packet and its AAD.
            path: User-selected destination path.
            packet: Immutable version 1 AES packet snapshot.
        """
        error = None
        try:
            Path(path).write_text(packet.to_json() + "\n", encoding="utf-8")
        except OSError as exc:
            error = f"Could not export AES packet: {exc}"
        self._packet_export_results.put(
            (export_id, generation, session_id, path, error))

    def _drain_packet_export_results(self) -> None:
        """Apply packet-file results only while the originating packet is current."""
        while True:
            try:
                export_id, generation, session_id, path, error = (
                    self._packet_export_results.get_nowait())
            except queue.Empty:
                return
            if export_id != self._packet_export_serial:
                continue
            self._packet_export_pending = False
            current_generation = getattr(self.controller, "generation", None)
            is_current = (
                generation == current_generation and
                generation == self._packet_generation and
                session_id == self._packet_session_id)
            if not is_current:
                pass
            elif error is not None:
                self._status_error(error)
            else:
                self.status_var.set("AES packet exported")
                self._append_log(f"AES packet exported to {Path(path).name}")
            self._update_controls()

    def _clear_encrypted_packet(self) -> None:
        """Forget the packet while an admitted file write drains normally."""
        self._encrypted_packet = None
        self._packet_session_id = None
        self._packet_generation = None

    def _import_ciphertext(self) -> None:
        session_id = self._session_id
        generation = getattr(self.controller, "generation", None)
        if session_id is None:
            self._status_error("Generate a key pair before importing ciphertext")
            return
        if self._import_pending:
            self._status_error("A ciphertext file is already being read")
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Import ciphertext",
            filetypes=(("Binary files", "*.bin"), ("All files", "*.*")))
        if not path:
            return
        self._import_serial += 1
        import_id = self._import_serial
        self._import_pending = True
        self.status_var.set("Reading ciphertext file")
        self._update_controls()
        worker = threading.Thread(
            target=self._read_ciphertext_worker,
            args=(import_id, path, session_id, generation),
            name="nodea-ciphertext-file", daemon=True)
        worker.start()

    def _read_ciphertext_worker(self, import_id: int, path: str,
                                session_id: int, generation) -> None:
        ciphertext = None
        error = None
        try:
            with Path(path).open("rb") as source:
                ciphertext = source.read(CIPHERTEXT_SIZE + 1)
            if len(ciphertext) != CIPHERTEXT_SIZE:
                error = "ciphertext file must contain exactly 1088 bytes"
        except OSError as exc:
            error = f"Could not read ciphertext file: {exc}"
        self._file_results.put((import_id, session_id, generation, ciphertext, error))

    def _drain_file_results(self) -> None:
        while True:
            try:
                import_id, session_id, generation, ciphertext, error = (
                    self._file_results.get_nowait())
            except queue.Empty:
                break
            if import_id != self._import_serial:
                continue
            self._import_pending = False
            current_generation = getattr(self.controller, "generation", None)
            if (generation != current_generation or session_id != self._session_id or
                    self._state is not WorkflowState.WAITING_FOR_CIPHERTEXT):
                self._status_error("Ciphertext import canceled because the session changed")
                self._update_controls()
                continue
            if error is not None:
                self._status_error(error)
                self._update_controls()
                continue
            try:
                self.controller.submit_ciphertext(session_id, bytes(ciphertext))
            except (ValueError, RuntimeError) as exc:
                self._status_error(str(exc))
            self._update_controls()
        self._drain_packet_export_results()

    def _update_controls(self) -> None:
        connected = self._state not in (WorkflowState.DISCONNECTED, WorkflowState.ERROR)
        self.connect_button.configure(state="disabled" if connected else "normal")
        self.disconnect_button.configure(state="normal" if connected else "disabled")
        self.start_button.configure(state="normal" if self._state is WorkflowState.READY else "disabled")
        has_key = self._session_id is not None and self._public_key is not None
        self.export_button.configure(state="normal" if has_key else "disabled")
        self.import_button.configure(
            state="normal" if has_key and not self._import_pending and
            self._state is WorkflowState.WAITING_FOR_CIPHERTEXT else "disabled")
        has_packet = (
            isinstance(self._encrypted_packet, GcmPacket) and
            self._packet_generation == getattr(self.controller, "generation", None))
        self.export_aes_button.configure(
            state="normal" if has_packet and not self._packet_export_pending else "disabled")

    def _append_log(self, message: str, session_id: int | None = None) -> None:
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        if session_id is not None:
            message = f"[{timestamp}] [session {session_id}] {message}"
        else:
            message = f"[{timestamp}] {message}"
        self.event_log.configure(state="normal")
        self.event_log.insert("end", message + "\n")
        self.event_log.see("end")
        self.event_log.configure(state="disabled")

    def _set_aes_result(self, message: str) -> None:
        self.aes_result.configure(state="normal")
        self.aes_result.delete("1.0", "end")
        self.aes_result.insert("1.0", message)
        self.aes_result.configure(state="disabled")

    def _status_error(self, message: str, session_id: int | None = None) -> None:
        self.status_var.set(message)
        self._append_log(message, session_id)


def create_app(root: tk.Tk | None = None, controller=None) -> NodeAGui:
    """Create the GUI with a new controller unless a test controller is supplied."""
    if root is None:
        root = tk.Tk()
    if controller is None:
        from controller import NodeAController
        controller = NodeAController()
    return NodeAGui(root, controller)
