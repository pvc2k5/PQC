"""Giao dien tram nhan: TCP -> Encaps (PC hoac STM32) -> giai ma AES-GCM."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
from serial.tools import list_ports
from kem_backends import NativeKem, UartKem
from receiver_server import BridgeServer
from sender_simulator import send_text

MODES = {'Demo trên PC': 'demo', 'STM32 qua UART': 'uart'}


class ReceiverApp:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue(maxsize=1000)  # thread mang -> giao dien
        self.server = None
        self.busy = False
        self.mode = tk.StringVar(value='Demo trên PC')
        self.com = tk.StringVar()
        self.baud = tk.StringVar(value='115200')
        self.host = tk.StringVar(value='127.0.0.1')
        self.port = tk.StringVar(value='8765')
        self.tamper = tk.BooleanVar()
        self.status = tk.StringVar(value='Chưa kết nối')
        self.timing = tk.StringVar(value='Encaps: —')
        root.title('ML-KEM-768 Receiver')
        root.minsize(620, 560)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self._layout()
        self.refresh_ports()
        root.after(80, self._poll)

    # ----- Giao dien -----
    def _layout(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill='both', expand=True)
        main.columnconfigure(0, weight=1)
        for row in (2, 4, 6):
            main.rowconfigure(row, weight=1)

        config = ttk.LabelFrame(main, text='Kết nối', padding=8)
        config.grid(row=0, sticky='ew')
        config.columnconfigure((1, 3), weight=1)
        mode = ttk.Combobox(config, textvariable=self.mode, values=list(MODES), state='readonly')
        self.com_box = ttk.Combobox(config, textvariable=self.com, postcommand=self.refresh_ports)
        self.inputs = [mode, self.com_box]
        self._field(config, 0, 0, 'Thiết bị Encaps', mode)
        self._field(config, 0, 2, 'Cổng COM', self.com_box)
        for row, column, text, variable in [(1, 0, 'Địa chỉ nhận', self.host), (1, 2, 'Cổng TCP', self.port),
                                            (2, 2, 'Baud', self.baud)]:
            entry = ttk.Entry(config, textvariable=variable)
            self.inputs.append(entry)
            self._field(config, row, column, text, entry)
        buttons = ttk.Frame(config)
        buttons.grid(row=2, column=0, columnspan=2, sticky='w')
        self.start_btn = ttk.Button(buttons, text='Bắt đầu nhận', command=self.start)
        self.start_btn.pack(side='left')
        self.stop_btn = ttk.Button(buttons, text='Dừng', command=self.stop, state='disabled')
        self.stop_btn.pack(side='left', padx=6)

        ttk.Label(main, text='Bản tin gửi thử (PC giả lập phía FPGA)').grid(row=1, sticky='w', pady=(10, 2))
        self.input = tk.Text(main, height=3, wrap='word')
        self.input.grid(row=2, sticky='nsew')
        self.input.insert('1.0', 'Xin chào từ ML-KEM-768!')
        send = ttk.Frame(main)
        send.grid(row=3, sticky='ew', pady=4)
        self.demo_btn = ttk.Button(send, text='Gửi bản tin demo', command=self.demo)
        self.demo_btn.pack(side='left')
        ttk.Checkbutton(send, text='Thử sửa bản mã', variable=self.tamper).pack(side='left', padx=10)

        received = ttk.LabelFrame(main, text='Nội dung nhận được', padding=6)
        received.grid(row=4, sticky='nsew')
        self.output = tk.Text(received, height=4, wrap='word', state='disabled')
        self.output.pack(fill='both', expand=True)
        ttk.Label(main, textvariable=self.timing).grid(row=5, sticky='w', pady=6)

        log = ttk.LabelFrame(main, text='Nhật ký', padding=6)
        log.grid(row=6, sticky='nsew')
        self.log = tk.Text(log, height=7, wrap='word', state='disabled')
        self.log.pack(fill='both', expand=True)
        ttk.Label(main, textvariable=self.status).grid(row=7, sticky='w', pady=(6, 0))

    @staticmethod
    def _field(parent, row, column, text, widget):
        ttk.Label(parent, text=text).grid(row=row, column=column, sticky='w', padx=(0, 6), pady=3)
        widget.grid(row=row, column=column + 1, sticky='ew', padx=(0, 10), pady=3)

    def refresh_ports(self):
        ports = list(list_ports.comports())
        self.com_box['values'] = [p.device for p in ports]
        usb = [p.device for p in ports if p.vid is not None]  # bo qua cong COM ao
        if not self.com.get() and usb:
            self.com.set(usb[0])

    def _set_running(self, running):
        for widget in self.inputs:
            widget.configure(state='disabled' if running else 'normal')
        if not running:
            self.inputs[0].configure(state='readonly')
        self.start_btn.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')

    @staticmethod
    def _write(widget, text, append=False):
        widget.configure(state='normal')
        if not append:
            widget.delete('1.0', 'end')
        widget.insert('end', text)
        widget.see('end')
        widget.configure(state='disabled')

    def _log(self, text):
        self._write(self.log, time.strftime('%H:%M:%S ') + text + '\n', append=True)

    # ----- Dieu khien -----
    def emit(self, kind, **data):
        try:
            self.events.put_nowait((kind, data))
        except queue.Full:
            pass

    def start(self):
        if self.server and self.server.thread.is_alive():
            return self.server
        try:
            port = int(self.port.get())
            if not 0 <= port <= 65535:
                raise ValueError('Cổng TCP phải từ 0 đến 65535')
            factory = NativeKem
            if MODES[self.mode.get()] == 'uart':
                com, baud = self.com.get().strip(), int(self.baud.get())
                if not com or baud <= 0:
                    raise ValueError('Chọn cổng COM và baud hợp lệ')
                factory = lambda: UartKem(com, baud)
            self._set_running(True)
            self.status.set('Đang mở kết nối…')
            self.server = BridgeServer(factory, self.host.get().strip(), port, self.emit).start()
            return self.server
        except Exception as exc:
            self._set_running(False)
            self.emit('error', detail=str(exc))
            return None

    def stop(self):
        if self.server:
            self.server.stop()

    def demo(self):
        server = None if self.busy else self.start()
        if server is None:
            return
        self.busy = True
        self.demo_btn.configure(state='disabled')
        text, tamper = self.input.get('1.0', 'end-1c'), self.tamper.get()
        threading.Thread(target=self._send_demo, args=(server, text, tamper), daemon=True).start()

    def _send_demo(self, server, text, tamper):
        try:
            if not server.ready.wait(5) or server.error or not server.address:
                raise RuntimeError(server.error or 'Không mở được server')
            host, port = server.address[:2]
            result = send_text('127.0.0.1' if host == '0.0.0.0' else host, port, text, tamper)
            detail = ('Bản tin bị sửa đã bị từ chối' if result == 'TAMPER_REJECTED'
                      else 'Máy gửi đã nhận xác nhận')
        except Exception as exc:
            detail = 'Gửi thử không hoàn tất: ' + str(exc)
        self.emit('demo_done', detail=detail)

    def close(self):
        self.stop()
        self.root.destroy()

    # ----- Su kien tu thread mang -----
    def _poll(self):
        for _ in range(100):
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            getattr(self, '_on_' + kind)(data)
        self.root.after(80, self._poll)

    def _on_listening(self, data):
        self.status.set('Đang nhận tại ' + data['address'])
        self._log('Mở TCP ' + data['address'])

    def _on_session(self, data):
        self._write(self.output, '')
        self.timing.set('Encaps: —')
        self._log(f"Kết nối từ {data['peer']}, phiên {data['session'][:8]}")

    def _on_step(self, data):
        if 'encaps_ms' in data:
            text = f"Encaps (tổng vòng): {data['encaps_ms']:.2f} ms"
            if data.get('mcu_ms') is not None:
                text += f" | Encaps thuần trên MCU: {data['mcu_ms']:.2f} ms ({data['cycles']:,} chu kỳ)"
            self.timing.set(text)
        self._log(data['detail'])

    def _on_plaintext(self, data):
        self._write(self.output, data['text'])
        self.timing.set(f"{self.timing.get()} | AES + HKDF: {data['aes_ms']:.2f} ms")
        self.status.set('GCM hợp lệ, đã giải mã thành công')

    def _on_error(self, data):
        self.status.set('Lỗi: ' + data['detail'])
        self._log('LỖI: ' + data['detail'])

    def _on_demo_done(self, data):
        self.busy = False
        self.demo_btn.configure(state='normal')
        self._log(data['detail'])

    def _on_stopped(self, data):
        self._set_running(False)
        self._log('Đã đóng kết nối')
        if not (self.server and self.server.error):
            self.status.set('Đã dừng')


if __name__ == '__main__':
    root = tk.Tk()
    ReceiverApp(root)
    root.mainloop()
