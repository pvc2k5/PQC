"""Giao diện Node B: pk.bin -> Encaps trên board -> ct.bin -> packet.json -> văn bản."""
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from cryptography.exceptions import InvalidTag
from serial.tools import list_ports
from client import NodeBClient, decrypt_file, read_public_key
from peer_protocol import DEFAULT_PEER_PORT
from peer_server import PeerServer


class NodeBApp:
    def __init__(self, root, client_factory=NodeBClient):
        self.root, self.client_factory = root, client_factory
        self.client = None
        self.result = None
        self.server = None
        self.peer_events = queue.Queue()
        self.events = queue.Queue()
        self._active_session_id = None
        self._debug_secret = None
        self.port = tk.StringVar()
        self.status = tk.StringVar(value='Chưa kết nối')
        self.timing = tk.StringVar(value='Encaps trên board: —')
        root.title('Node B - ML-KEM-768 Encaps')
        root.minsize(600, 400)
        root.protocol('WM_DELETE_WINDOW', self.close)
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text='Cổng COM').grid(row=0, column=0, sticky='w')
        self.ports = ttk.Combobox(frame, textvariable=self.port, postcommand=self.refresh_ports)
        self.ports.grid(row=0, column=1, sticky='ew', padx=6)
        self.connect_btn = ttk.Button(frame, text='Kết nối', command=self.connect)
        self.connect_btn.grid(row=0, column=2)
        buttons = ttk.Frame(frame)
        buttons.grid(row=1, column=0, columnspan=3, sticky='w', pady=8)
        self.encaps_btn = ttk.Button(buttons, text='1. Mở pk.bin và Encaps', command=self.encaps)
        self.save_btn = ttk.Button(buttons, text='2. Lưu ct.bin', command=self.save_ct)
        self.decrypt_btn = ttk.Button(buttons, text='3. Mở packet.json và giải mã', command=self.decrypt)
        for button in (self.encaps_btn, self.save_btn, self.decrypt_btn):
            button.pack(side='left', padx=(0, 6))
        ttk.Label(frame, textvariable=self.timing).grid(row=2, column=0, columnspan=3, sticky='w')
        self.output = tk.Text(frame, height=8, wrap='word', state='disabled')
        self.output.grid(row=3, column=0, columnspan=3, sticky='nsew', pady=8)
        self._build_peer_row(frame)
        self.history = tk.Text(frame, height=5, wrap='word', state='disabled')
        self.history.grid(row=5, column=0, columnspan=3, sticky='nsew', pady=(0, 6))
        ttk.Label(frame, textvariable=self.status).grid(row=6, column=0, columnspan=3, sticky='w')
        self.refresh_ports()
        self._update()
        root.after(80, self._poll)

    def _build_peer_row(self, parent):
        """Thêm các ô điều khiển server TCP vào khung cha."""
        row = ttk.Frame(parent)
        row.grid(row=4, column=0, columnspan=3, sticky='w', pady=(0, 8))
        self.host = tk.StringVar(value='127.0.0.1')
        self.tcp_port = tk.StringVar(value=str(DEFAULT_PEER_PORT))
        ttk.Label(row, text='Địa chỉ nhận').pack(side='left')
        ttk.Entry(row, textvariable=self.host, width=16).pack(side='left', padx=6)
        ttk.Label(row, text='Cổng').pack(side='left')
        ttk.Entry(row, textvariable=self.tcp_port, width=7).pack(side='left', padx=6)
        self.listen_btn = ttk.Button(row, text='Nhận qua TCP', command=self.start_server)
        self.listen_btn.pack(side='left', padx=(0, 6))
        self.stop_btn = ttk.Button(row, text='Dừng', command=self.stop_server)
        self.stop_btn.pack(side='left')
        self.debug_secret_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text='Show derived key (debug)',
                        variable=self.debug_secret_var,
                        command=self._update_debug_secret).pack(side='left', padx=(8, 0))
        self.debug_secret_label = ttk.Label(parent, text='Debug logs can decrypt this session')
        self.debug_secret_label.grid(row=7, column=0, columnspan=3, sticky='w')
        self.debug_secret_label.grid_remove()

    def start_server(self):
        """Phục vụ Node A bằng board đang kết nối."""
        board = self.client
        try:
            server = PeerServer(board.encaps, self._emit_peer, self.host.get().strip(),
                                int(self.tcp_port.get()))
        except (OSError, OverflowError, ValueError) as exc:
            self.status.set(f'Lỗi: {exc}')
            return
        self.server = server
        self.result = None  # phiên thủ công và phiên TCP không dùng chung khóa
        self._show('')
        server.start()
        self.status.set('Đang chờ Node A tại {}:{}'.format(*server.address[:2]))
        self._update()

    def stop_server(self):
        """Yêu cầu dừng server. Sự kiện stopped sẽ bật lại các nút."""
        if self.server is not None:
            self.server.stop()

    def _emit_peer(self, kind, **data):
        self.peer_events.put((kind, data))

    def _handle_peer(self, kind, data):
        session_id = data.get('session_id')
        if (kind != 'public_key' and session_id is not None and
                session_id != self._active_session_id):
            return
        if kind == 'public_key':
            self._active_session_id = data['session_id']
            self._debug_secret = None
            self._clear_debug_secret()
            self._show('')
            self.status.set(f"Đã nhận khóa công khai từ {data['source']}, đang chạy Encaps")
            self._append_history('Received public key', data['session_id'])
        elif kind == 'encaps':
            if data['board_ms'] is not None:
                self.timing.set(f"Encaps trên board: {data['board_ms']:.3f} ms")
            self.status.set('Đã gửi ciphertext, chờ gói AES')
            if self.debug_secret_var.get() and len(data['shared_secret']) == 32:
                self._debug_secret = (data['session_id'], bytes(data['shared_secret']))
                self._update_debug_secret()
            self._append_history(
                f"Encaps complete; shared-secret fingerprint {data['fingerprint']}",
                data['session_id'])
        elif kind == 'plaintext':
            self._show(data['text'])
            self.status.set('GCM hợp lệ, đã giải mã')
            self._append_history('Plaintext authenticated', data['session_id'])
        elif kind == 'acknowledged':
            self._active_session_id = None
            self.status.set('GCM hợp lệ, đã giải mã và báo cho Node A')
            self._append_history('Shared-secret fingerprint MATCH; Node A verified',
                                 data['session_id'])
            self._clear_debug_secret()
        elif kind == 'rejected':
            self._active_session_id = None
            self._show('')
            self.status.set('Từ chối: tag AES-GCM không hợp lệ')
            self._append_history('AES-GCM rejected; shared-secret fingerprints MATCH',
                                 data['session_id'])
            self._clear_debug_secret()
        elif kind == 'mismatch':
            self._active_session_id = None
            self._show('')
            self.status.set('Shared-secret fingerprint MISMATCH; packet rejected')
            self._append_history(
                f"Shared-secret fingerprint MISMATCH (Node A {data['peer_fingerprint']})",
                data['session_id'])
            self._clear_debug_secret()
        elif kind == 'error':
            self._append_history(f"Peer error: {data['message']}",
                                 data.get('session_id', self._active_session_id))
            self._active_session_id = None
            self._clear_debug_secret()
            self.status.set(f"Lỗi: {data['message']}")
            if self.client is not None and not self.client.connected:
                self.client = None
                self.stop_server()
                self.status.set(f"Lỗi board: {data['message']}. Hãy kết nối lại.")
        elif kind == 'stopped':
            self.server = None
            self._active_session_id = None
            self._clear_debug_secret()
            self._update()

    def _update_debug_secret(self):
        if (self.debug_secret_var.get() and self._debug_secret is not None and
                self._debug_secret[0] == self._active_session_id):
            self.debug_secret_label.configure(
                text=f"WARNING: debug logs can decrypt this session. Derived key: "
                     f"{self._debug_secret[1].hex()}")
            self.debug_secret_label.grid()
        else:
            self._clear_debug_secret()

    def _clear_debug_secret(self):
        self._debug_secret = None
        self.debug_secret_label.configure(text='Debug logs can decrypt this session')
        self.debug_secret_label.grid_remove()

    def _append_history(self, message, session_id=None):
        timestamp = datetime.now().astimezone().isoformat(timespec='seconds')
        marker = f' [session {session_id}]' if session_id is not None else ''
        self.history.configure(state='normal')
        self.history.insert('end', f'[{timestamp}]{marker} {message}\n')
        self.history.see('end')
        self.history.configure(state='disabled')

    def refresh_ports(self):
        ports = list(list_ports.comports())
        self.ports['values'] = [p.device for p in ports]
        usb = [p.device for p in ports if p.vid is not None]
        if not self.port.get() and usb:
            self.port.set(usb[0])

    def _update(self, busy=False):
        def state(button, enabled):
            button.configure(state='normal' if enabled and not busy else 'disabled')
        idle = self.server is None
        state(self.connect_btn, idle)
        state(self.encaps_btn, idle and self.client is not None)
        state(self.save_btn, idle and self.result is not None)
        state(self.decrypt_btn, idle and self.result is not None)
        state(self.listen_btn, idle and self.client is not None)
        state(self.stop_btn, not idle)

    def _work(self, text, job, done):
        """Chạy công việc với cổng COM ngoài luồng Tk để giao diện không bị treo."""
        self.status.set(text)
        self._update(busy=True)

        def target():
            try:
                self.events.put((done, job(), None))
            except Exception as exc:
                self.events.put((done, None, exc))
        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        while not self.peer_events.empty():
            kind, data = self.peer_events.get()
            self._handle_peer(kind, data)
        while not self.events.empty():
            done, value, error = self.events.get()
            if error is None:
                done(value)
            else:
                self.client = None  # client tự đóng khi board báo lỗi
                self.status.set(f'Lỗi: {error}. Hãy kết nối lại.')
            self._update()
        self.root.after(80, self._poll)

    def connect(self):
        port = self.port.get().strip()
        old, self.client, self.result = self.client, None, None
        self._show('')

        def job():
            if old is not None:
                old.close()
            client = self.client_factory(port)
            client.connect()
            return client
        self._work('Đang kết nối…', job, self._connected)

    def _connected(self, client):
        self.client = client
        self.status.set('Đã kết nối Node B')

    def encaps(self):
        path = filedialog.askopenfilename(title='pk.bin của Node A')
        if path:
            self.run_encaps(path)

    def run_encaps(self, path):
        try:
            key = read_public_key(path)
        except (OSError, ValueError) as exc:
            self.status.set(f'Lỗi: {exc}')
            return
        self.result = None  # không bao giờ giải mã bằng khóa của lần trước
        self._show('')
        client = self.client
        self._work('Đang chạy Encaps trên board…', lambda: client.encaps(key), self._encapsulated)

    def _encapsulated(self, result):
        self.result = result
        if result.board_ms is not None:
            self.timing.set(f'Encaps trên board: {result.board_ms:.3f} ms')
        self.status.set('Encaps xong. Lưu ct.bin và gửi cho Node A.')

    def save_ct(self):
        path = filedialog.asksaveasfilename(initialfile='ct.bin', defaultextension='.bin')
        if path:
            try:
                Path(path).write_bytes(self.result.ciphertext)
                self.status.set('Đã lưu ct.bin. Chờ packet.json của Node A.')
            except OSError as exc:
                self.status.set(f'Lỗi: {exc}')

    def decrypt(self):
        path = filedialog.askopenfilename(title='packet.json của Node A')
        if path:
            self.run_decrypt(path)

    def run_decrypt(self, path):
        self._show('')
        try:
            self._show(decrypt_file(path, self.result.shared_secret))
            self.status.set('GCM hợp lệ, đã giải mã')
        except InvalidTag:
            self.status.set('Từ chối: tag AES-GCM không hợp lệ')
        except (OSError, ValueError) as exc:
            self.status.set(f'Lỗi: {exc}')

    def _show(self, text):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

    def close(self):
        self.stop_server()
        if self.client is not None:
            threading.Thread(target=self.client.close, daemon=True).start()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    NodeBApp(root)
    root.mainloop()
