"""Tram nhan: TCP -> Encaps backend -> TCP -> AES-GCM -> giao dien."""
import secrets
import socket
import threading
import time
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from protocol import (ProtocolError, MAX_TEXT, message, expect, receive, send,
                      unpack_bytes, pack_bytes, aes_key, aad)


class BridgeServer:
    def __init__(self, backend_factory, host='127.0.0.1', port=8765, emit=None, timeout=20):
        self.factory, self.host, self.port = backend_factory, host, port
        self.emit = emit or (lambda kind, **data: None)
        self.timeout = timeout
        self.cancel = threading.Event()
        self.ready = threading.Event()
        self.address = None
        self.error = None
        self.listener = self.client = None
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.cancel.set()
        for sock in (self.client, self.listener):
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                sock.close()

    def _run(self):
        backend = None
        try:
            backend = self.factory()
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                self.listener = listener
                listener.bind((self.host, self.port))
                listener.listen(2)
                listener.settimeout(0.25)
                self.address = listener.getsockname()
                self.emit('listening', address=f'{self.address[0]}:{self.address[1]}')
                self.ready.set()
                while not self.cancel.is_set():
                    try:
                        client, address = listener.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        if self.cancel.is_set():
                            break
                        raise
                    self.client = client
                    with client:
                        client.settimeout(self.timeout)
                        try:
                            self._session(client, backend, address)
                        except (ProtocolError, InvalidTag, UnicodeError, OSError, RuntimeError) as exc:
                            if not self.cancel.is_set():
                                detail = ('Xac thuc AES-GCM that bai: khong hien thi ban ro.'
                                          if isinstance(exc, InvalidTag) else str(exc))
                                self.emit('error', detail=detail)
                                try:
                                    send(client, dict(v=1, type='error', code='SESSION_FAILED'))
                                except OSError:
                                    pass
                        finally:
                            self.client = None
        except Exception as exc:
            self.error = str(exc)
            if not self.cancel.is_set():
                self.emit('error', detail=self.error)
        finally:
            try:
                if backend is not None:
                    backend.close()
            finally:
                self.ready.set()
                self.emit('stopped')

    def _session(self, client, backend, address):
        # Moi ket noi chi xu ly mot ban tin, tao phien va khoa moi.
        session = secrets.token_hex(16)
        self.emit('session', peer=address[0], session=session)
        send(client, message('hello', session, kem='ML-KEM-768'))
        offer = receive(client)
        expect(offer, 'key_offer', session)
        pk = unpack_bytes(offer, 'ek', 1184)
        self.emit('step', index=0, detail='Đã nhận khóa công khai: 1184 byte')
        start = time.perf_counter()
        ct, ss = backend.encaps(pk, session, self.cancel)
        if self.cancel.is_set():
            return
        encaps_ms = (time.perf_counter() - start) * 1000
        stats = getattr(backend, 'last_stats', None) or {}
        detail = 'Encaps hoàn tất; khóa chung giữ tại PC'
        if stats.get('mcu_ms') is not None:
            # Firmware gui so chu ky DWT: tach rieng tinh toan tren MCU va truyen UART.
            detail += (f" • MCU {stats['mcu_ms']:.2f} ms ({stats['cycles']:,} chu kỳ @ "
                       f"{stats['clock_hz'] / 1e6:g} MHz), UART + chờ {encaps_ms - stats['mcu_ms']:.1f} ms")
        self.emit('step', index=1, detail=detail, encaps_ms=encaps_ms,
                  mcu_ms=stats.get('mcu_ms'), cycles=stats.get('cycles'), clock_hz=stats.get('clock_hz'))
        send(client, message('kem_result', session, ct=pack_bytes(ct)))
        self.emit('step', index=2, detail='Đã trả bản mã KEM: 1088 byte')
        packet = receive(client)
        expect(packet, 'encrypted_text', session)
        if type(packet.get('seq')) is not int or packet['seq'] != 0:
            raise ProtocolError('Sai sequence: moi phien chi nhan mot ban tin seq=0')
        nonce = unpack_bytes(packet, 'nonce', 12)
        ciphertext = unpack_bytes(packet, 'ciphertext', maximum=MAX_TEXT + 16)
        if len(ciphertext) < 16:
            raise ProtocolError('Ban ma AES thieu tag')
        self.emit('step', index=3, detail=f'Đã nhận AES-GCM: {len(ciphertext)} byte gồm tag')
        aes_start = time.perf_counter()
        plaintext = AESGCM(aes_key(ss, session)).decrypt(nonce, ciphertext, aad(session))
        aes_ms = (time.perf_counter() - aes_start) * 1000
        text = plaintext.decode('utf-8')
        self.emit('step', index=4, detail='Thẻ GCM hợp lệ; giải mã thành công')
        self.emit('plaintext', text=text, size=len(plaintext), aes_ms=aes_ms,
                  total_ms=(time.perf_counter() - start) * 1000)
        send(client, message('ack', session, seq=0, status='verified'))
        # Python khong bao dam xoa tat ca ban sao khoa trong RAM.
        ss = b''
