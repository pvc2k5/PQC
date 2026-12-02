"""Node B desktop app: pk.bin -> Encaps on the board -> ct.bin -> packet.json -> text."""
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from cryptography.exceptions import InvalidTag
from serial.tools import list_ports
from client import NodeBClient, decrypt_file, read_public_key


class NodeBApp:
    def __init__(self, root, client_factory=NodeBClient):
        self.root, self.client_factory = root, client_factory
        self.client = None
        self.result = None
        self.events = queue.Queue()
        self.port = tk.StringVar()
        self.status = tk.StringVar(value='Chưa kết nối')
        self.timing = tk.StringVar(value='Encaps trên PS: —')
        root.title('Node B - ML-KEM-768 Encaps')
        root.minsize(560, 360)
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
        ttk.Label(frame, textvariable=self.status).grid(row=4, column=0, columnspan=3, sticky='w')
        self.refresh_ports()
        self._update()
        root.after(80, self._poll)

    def refresh_ports(self):
        ports = list(list_ports.comports())
        self.ports['values'] = [p.device for p in ports]
        usb = [p.device for p in ports if p.vid is not None]
        if not self.port.get() and usb:
            self.port.set(usb[0])

    def _update(self, busy=False):
        def state(button, enabled):
            button.configure(state='normal' if enabled and not busy else 'disabled')
        state(self.connect_btn, True)
        state(self.encaps_btn, self.client is not None)
        state(self.save_btn, self.result is not None)
        state(self.decrypt_btn, self.result is not None)

    def _work(self, text, job, done):
        """Run a serial job off the Tk thread."""
        self.status.set(text)
        self._update(busy=True)

        def target():
            try:
                self.events.put((done, job(), None))
            except Exception as exc:
                self.events.put((done, None, exc))
        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        while not self.events.empty():
            done, value, error = self.events.get()
            if error is None:
                done(value)
            else:
                self.client = None  # the client closes itself on board errors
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
        self.result = None  # never decrypt with an older secret
        self._show('')
        client = self.client
        self._work('Đang chạy Encaps trên board…', lambda: client.encaps(key), self._encapsulated)

    def _encapsulated(self, result):
        self.result = result
        if result.board_ms is not None:
            self.timing.set(f'Encaps trên PS: {result.board_ms:.3f} ms')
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
        if self.client is not None:
            threading.Thread(target=self.client.close, daemon=True).start()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    NodeBApp(root)
    root.mainloop()
