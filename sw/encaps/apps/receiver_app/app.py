"""Giao dien desktop Python cho tram nhan."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog
from serial.tools import list_ports
from kem_backends import NativeKem, UartKem
from receiver_server import BridgeServer
from sender_simulator import send_text

BG, CARD, INK, MUTED = '#F1F5F9', '#FFFFFF', '#162B42', '#62758A'
NAVY, TEAL, GREEN, RED = '#10263D', '#087E8B', '#178357', '#B74343'


class BridgeApp:
    def __init__(self, root):
        self.root = root
        root.title('ML-KEM-768 Receiver')
        root.geometry('1230x850')
        root.minsize(1050, 760)
        root.configure(bg=BG)
        self.events = queue.Queue(maxsize=1000)
        self.server = None
        self.busy = False
        self.received = 0
        self.log_lines = []
        self.mode = tk.StringVar(value='demo')
        self.host = tk.StringVar(value='127.0.0.1')
        self.port = tk.StringVar(value='8765')
        self.com = tk.StringVar()
        self.baud = tk.StringVar(value='115200')
        self.tamper = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value='Sẵn sàng • chưa mở kết nối')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TCombobox', padding=6)
        style.configure('TEntry', padding=6)
        self._layout()
        self.refresh_ports()
        root.after(80, self._poll)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def label(self, parent, text, size=10, color=INK, bg=CARD, bold=False, **kw):
        return tk.Label(parent, text=text, font=('Segoe UI', size, 'bold' if bold else 'normal'),
                        fg=color, bg=bg, **kw)

    def button(self, parent, text, command, color=TEAL):
        return tk.Button(parent, text=text, command=command, bg=color, fg='white',
                         activebackground=NAVY, activeforeground='white', relief='flat',
                         font=('Segoe UI', 10, 'bold'), padx=14, pady=10, cursor='hand2')

    def _layout(self):
        sidebar = tk.Frame(self.root, bg=NAVY, width=270)
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        self.label(sidebar, 'ML-KEM  /  LINK', 19, 'white', NAVY, True).pack(anchor='w', padx=22, pady=(27, 4))
        self.label(sidebar, 'TRẠM NHẬN • PC', 10, '#63D3CE', NAVY, True).pack(anchor='w', padx=23)
        self.label(sidebar, 'Cầu nối mạng ↔ UART\nGiải mã nội dung trên PC', 11, '#BDD0E2', NAVY,
                   justify='left').pack(anchor='w', padx=23, pady=(14, 24))
        self.label(sidebar, '01   CHỌN THIẾT BỊ ENCAPS', 9, '#91ABC4', NAVY, True).pack(anchor='w', padx=22)
        self.radios = []
        for value, title in [('demo', 'Demo trên PC'), ('uart', 'STM32 qua UART')]:
            radio = tk.Radiobutton(sidebar, text=title, variable=self.mode, value=value,
                command=self._mode_changed, bg=NAVY, fg='white', selectcolor='#24405D',
                activebackground=NAVY, activeforeground='white', font=('Segoe UI', 11), anchor='w')
            radio.pack(fill='x', padx=18, pady=4)
            self.radios.append(radio)
        self.label(sidebar, 'Cổng serial', 10, '#BDD0E2', NAVY).pack(anchor='w', padx=22, pady=(12, 4))
        self.com_box = ttk.Combobox(sidebar, textvariable=self.com, width=23)
        self.com_box.pack(fill='x', padx=22)
        self.refresh_btn = self.button(sidebar, 'Quét cổng UART', self.refresh_ports, '#29455F')
        self.refresh_btn.pack(fill='x', padx=22, pady=8)
        self.label(sidebar, 'Baud rate', 10, '#BDD0E2', NAVY).pack(anchor='w', padx=22, pady=(4, 4))
        self.baud_entry = ttk.Entry(sidebar, textvariable=self.baud)
        self.baud_entry.pack(fill='x', padx=22)
        self.label(sidebar, '02   ĐỊA CHỈ NHẬN TCP', 9, '#91ABC4', NAVY, True).pack(anchor='w', padx=22, pady=(24, 8))
        self.host_entry = ttk.Entry(sidebar, textvariable=self.host)
        self.host_entry.pack(fill='x', padx=22)
        self.port_entry = ttk.Entry(sidebar, textvariable=self.port)
        self.port_entry.pack(fill='x', padx=22, pady=8)
        self.label(sidebar, '127.0.0.1: demo trên cùng PC\n0.0.0.0: nhận từ máy trong LAN', 9, '#BDD0E2', NAVY,
                   justify='left').pack(anchor='w', padx=22, pady=(0, 12))
        self.start_btn = self.button(sidebar, 'Bắt đầu nhận', self.start)
        self.start_btn.pack(fill='x', padx=22, pady=4)
        self.stop_btn = self.button(sidebar, 'Dừng kết nối', self.stop, '#29455F')
        self.stop_btn.pack(fill='x', padx=22, pady=4)
        self.stop_btn.configure(state='disabled')
        self.label(sidebar, 'Giao thức demo v1\nChưa xác thực danh tính máy gửi.\nDùng localhost / LAN / VPN tin cậy.', 9,
                   '#BDD0E2', NAVY, justify='left').pack(side='bottom', anchor='w', padx=22, pady=22)

        main = tk.Frame(self.root, bg=BG)
        main.pack(side='left', fill='both', expand=True, padx=24, pady=22)
        self.label(main, 'Nhận bản tin. Theo dõi từng bước.', 21, INK, BG, True).pack(anchor='w')
        self.label(main, 'ML-KEM-768 thiết lập khóa  •  AES-256-GCM giải mã nội dung', 10, MUTED, BG).pack(anchor='w', pady=(5, 12))
        self.mode_label = self.label(main, '', 10, TEAL, '#E0F2F1', anchor='w', padx=12, pady=10)
        self.mode_label.pack(fill='x')
        self._mode_changed()
        self.status_label = tk.Label(main, textvariable=self.status, font=('Segoe UI', 10), bg=BG, fg=MUTED, anchor='w')
        self.status_label.pack(fill='x', pady=(10, 12))

        flow = tk.Frame(main, bg=BG)
        flow.pack(fill='x')
        self.steps = []
        for i, title in enumerate(['Nhận ek\n1184 byte', 'Encaps\nPC / STM32', 'Trả ct KEM\n1088 byte', 'Nhận AES\nBản mã + tag', 'Giải mã\nHiện nội dung']):
            flow.columnconfigure(i, weight=1, uniform='steps')
            lbl = self.label(flow, f'{i+1:02d}  {title}', 10, MUTED, CARD, True,
                             height=3, justify='left', padx=10)
            lbl.grid(row=0, column=i, sticky='ew', padx=(0, 6))
            self.steps.append(lbl)

        row = tk.Frame(main, bg=BG)
        row.pack(fill='x', pady=12)
        self.metrics = []
        self.metric_notes = []
        for title, initial in [('BẢN TIN HỢP LỆ', '0'), ('ENCAPS (TỔNG VÒNG)', '—'),
                               ('ENCAPS THUẦN TRÊN MCU', '—'), ('AES + KDF', '—')]:
            card = tk.Frame(row, bg=CARD, padx=14, pady=9)
            card.pack(side='left', fill='x', expand=True, padx=(0, 6))
            self.label(card, title, 9, MUTED).pack(anchor='w')
            lbl = self.label(card, initial, 18, INK, bold=True)
            lbl.pack(anchor='w')
            note = self.label(card, '', 8, MUTED)
            note.pack(anchor='w')
            self.metrics.append(lbl)
            self.metric_notes.append(note)

        panes = tk.Frame(main, bg=BG)
        panes.pack(fill='both', expand=True)
        panes.columnconfigure(0, weight=1, uniform='panes')
        panes.columnconfigure(1, weight=1, uniform='panes')
        panes.rowconfigure(0, weight=1)
        left = tk.Frame(panes, bg=CARD, padx=14, pady=12)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        right = tk.Frame(panes, bg=CARD, padx=14, pady=12)
        right.grid(row=0, column=1, sticky='nsew', padx=(6, 0))
        self.label(left, 'Máy gửi demo', 12, INK, bold=True).pack(anchor='w')
        self.label(left, 'Mô phỏng phía FPGA ngay trên PC này', 9, MUTED).pack(anchor='w', pady=(2, 8))
        self.input = tk.Text(left, height=5, wrap='word', font=('Segoe UI', 11), relief='flat',
                             bg='#F4F7FB', fg=INK, padx=10, pady=10)
        self.input.pack(fill='both', expand=True)
        self.input.insert('1.0', 'Xin chào!\nBản tin này đi qua TCP và được giải mã bằng AES-256-GCM.')
        tk.Checkbutton(left, text='Thử sửa bản mã để kiểm tra từ chối', variable=self.tamper,
                       bg=CARD, fg=MUTED, font=('Segoe UI', 9), anchor='w').pack(fill='x', pady=7)
        self.demo_btn = self.button(left, 'Gửi bản tin demo', self.demo)
        self.demo_btn.pack(fill='x')
        self.label(right, 'Nội dung nhận được', 12, INK, bold=True).pack(anchor='w')
        self.verified = self.label(right, 'Chờ bản tin có thẻ GCM hợp lệ', 9, MUTED)
        self.verified.pack(anchor='w', pady=(2, 8))
        self.output = tk.Text(right, height=6, wrap='word', font=('Segoe UI', 12), relief='flat',
                              bg='#F1F8F5', fg=INK, padx=12, pady=10, state='disabled')
        self.output.pack(fill='both', expand=True)
        self.label(right, 'Không hiển thị khóa bí mật hoặc khóa AES.', 9, MUTED).pack(anchor='w', pady=(8, 0))
        bottom = tk.Frame(main, bg=CARD, padx=14, pady=10)
        bottom.pack(fill='x', pady=(12, 0))
        head = tk.Frame(bottom, bg=CARD); head.pack(fill='x')
        self.label(head, 'Nhật ký giao tiếp', 11, bold=True).pack(side='left')
        tk.Button(head, text='Lưu nhật ký', command=self.save_log, relief='flat', bg=CARD,
                  fg=TEAL, font=('Segoe UI', 9)).pack(side='right')
        self.log = tk.Text(bottom, height=6, wrap='word', font=('Consolas', 9), relief='flat',
                           bg=CARD, fg=MUTED, state='disabled')
        self.log.pack(fill='x', pady=(5, 0))

    def _mode_changed(self):
        demo = self.mode.get() == 'demo'
        if hasattr(self, 'mode_label'):
            self.mode_label.configure(text=('DEMO PC  •  ML-KEM và AES chạy thật; FPGA / STM32 được mô phỏng'
                if demo else 'UART THẬT  •  Encaps chạy trên STM32; nút gửi demo mô phỏng phía FPGA trên PC này'))
        if hasattr(self, 'demo_btn'):
            # Ca hai che do deu tu thu duoc: o che do UART, KeyGen/Decaps chay tren PC
            # con Encaps di qua STM32 that, nen khong can phia FPGA de kiem tra.
            self.demo_btn.configure(state='disabled' if self.busy else 'normal')

    def refresh_ports(self):
        devices = list(list_ports.comports())
        ports = [p.device for p in devices]
        self.com_box['values'] = ports
        preferred = [p.device for p in devices if p.vid is not None]
        if not self.com.get() and preferred:
            self.com.set(preferred[0])

    def emit(self, kind, **data):
        try:
            self.events.put_nowait((kind, data))
        except queue.Full:
            pass

    def _controls(self, running):
        for widget in [self.host_entry, self.port_entry, self.com_box, self.baud_entry, *self.radios, self.refresh_btn, self.start_btn]:
            widget.configure(state='disabled' if running else 'normal')
        self.stop_btn.configure(state='normal' if running else 'disabled')

    def start(self):
        if self.server and self.server.thread.is_alive():
            return self.server
        try:
            port = int(self.port.get())
            if not 0 <= port <= 65535:
                raise ValueError('Cổng TCP phải từ 0 đến 65535')
            if self.mode.get() == 'demo':
                factory = NativeKem
            else:
                com, baud = self.com.get().strip(), int(self.baud.get())
                if not com or baud <= 0:
                    raise ValueError('Chọn cổng UART và baud rate hợp lệ')
                factory = lambda: UartKem(com, baud)
            self._controls(True)
            self.status.set('Đang mở kết nối…')
            self.server = BridgeServer(factory, self.host.get().strip(), port, self.emit).start()
            return self.server
        except Exception as exc:
            self._controls(False)
            self.emit('error', detail=str(exc))
            return None

    def stop(self):
        if self.server:
            self.server.stop()
        self.status.set('Đang dừng…')

    def demo(self):
        if self.busy:
            return
        text = self.input.get('1.0', 'end-1c')
        tamper = self.tamper.get()
        server = self.start()
        if server is None:
            return
        self.busy = True
        self.demo_btn.configure(state='disabled')
        def work():
            try:
                if not server.ready.wait(5) or server.error or not server.address:
                    raise RuntimeError(server.error or 'Không mở được server')
                host = server.address[0]
                if host == '0.0.0.0': host = '127.0.0.1'
                result = send_text(host, server.address[1], text, tamper)
                self.emit('demo_done', detail=('Demo sửa bản mã: phía nhận đã từ chối.'
                          if result == 'TAMPER_REJECTED' else 'Máy gửi đã nhận ACK xác nhận.'))
            except Exception as exc:
                self.emit('demo_done', detail='Demo không hoàn tất: ' + str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _set_output(self, value):
        self.output.configure(state='normal'); self.output.delete('1.0', 'end')
        self.output.insert('1.0', value); self.output.configure(state='disabled')

    def _append_log(self, text):
        self.log_lines.append(time.strftime('%H:%M:%S') + '  ' + text)
        self.log_lines = self.log_lines[-250:]
        self.log.configure(state='normal'); self.log.delete('1.0', 'end')
        self.log.insert('1.0', '\n'.join(self.log_lines)); self.log.see('end')
        self.log.configure(state='disabled')

    def _poll(self):
        for _ in range(100):
            try: kind, data = self.events.get_nowait()
            except queue.Empty: break
            if kind == 'listening':
                self.status.set('Đang lắng nghe TCP • ' + data['address'])
                self.status_label.configure(fg=TEAL)
                self._append_log('Mở TCP ' + data['address'])
            elif kind == 'session':
                self._set_output('')
                self.verified.configure(text='Đang chờ kiểm tra thẻ GCM', fg=MUTED)
                for label in self.steps: label.configure(bg=CARD, fg=MUTED)
                for metric in self.metrics[1:]: metric.configure(text='—')
                for note in self.metric_notes[1:]: note.configure(text='')
                self.status.set('Đang xử lý phiên ' + data['session'][:8])
                self._append_log('Kết nối từ ' + data['peer'] + ' • phiên ' + data['session'][:8])
            elif kind == 'step':
                self.steps[data['index']].configure(bg='#DDF3EB', fg=GREEN)
                if 'encaps_ms' in data:
                    self.metrics[1].configure(text=f"{data['encaps_ms']:.2f} ms")
                    self.metric_notes[1].configure(text='gồm truyền UART và chờ thiết bị'
                                                   if self.mode.get() == 'uart' else 'thư viện C trên PC')
                    if data.get('mcu_ms') is not None:
                        self.metrics[2].configure(text=f"{data['mcu_ms']:.2f} ms")
                        self.metric_notes[2].configure(
                            text=f"{data['cycles']:,} chu kỳ @ {data['clock_hz'] / 1e6:g} MHz")
                    elif self.mode.get() == 'demo':
                        self.metric_notes[2].configure(text='chỉ có khi chạy STM32')
                self._append_log(data['detail'])
            elif kind == 'plaintext':
                self.received += 1
                self.metrics[0].configure(text=str(self.received))
                self.metrics[3].configure(text=f"{data['aes_ms']:.2f} ms")
                self.metric_notes[3].configure(text=f"tổng phiên {data['total_ms']:.1f} ms")
                self._set_output(data['text'])
                self.verified.configure(text=f"GCM hợp lệ • {data['size']} byte UTF-8", fg=GREEN)
                self.status.set('Đã nhận thành công • đang chờ kết nối tiếp theo')
                self.status_label.configure(fg=GREEN)
            elif kind == 'error':
                self.status.set('Có lỗi • xem nhật ký')
                self.status_label.configure(fg=RED)
                self.verified.configure(text='Không có bản rõ mới được chấp nhận', fg=RED)
                self._append_log(data['detail'])
            elif kind == 'demo_done':
                self.busy = False; self._mode_changed(); self._append_log(data['detail'])
            elif kind == 'stopped':
                self._controls(False)
                self._append_log('Đã đóng kết nối mạng / UART.')
                if not (self.server and self.server.error): self.status.set('Đã dừng kết nối')
        self.root.after(80, self._poll)

    def save_log(self):
        path = filedialog.asksaveasfilename(defaultextension='.txt', filetypes=[('Nhật ký', '*.txt')])
        if path:
            try:
                with open(path, 'w', encoding='utf-8') as f: f.write('\n'.join(self.log_lines))
            except OSError as exc:
                self._append_log('Không lưu được nhật ký: ' + str(exc))

    def close(self):
        if self.server: self.server.stop()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    BridgeApp(root)
    root.mainloop()
