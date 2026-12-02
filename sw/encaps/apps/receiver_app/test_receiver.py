"""Kiem thu TCP loopback va UART gia lap; khong can board."""
import socket
import struct
import threading
import unittest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from kem_backends import NativeKem, UartKem
from receiver_server import BridgeServer
from sender_simulator import send_text
from protocol import (ProtocolError, MAX_FRAME, MAX_TEXT, encode, parse, message,
                      receive, send, pack_bytes, unpack_bytes, aes_key, aad)


class FakeUart:
    # Gia lap UART tra tung byte, chay ML-KEM that tren PC.
    def __init__(self, kem, fault=None):
        self.kem, self.fault = kem, fault
        self.buffer = bytearray()
        self.closed = False

    def reset_input_buffer(self): self.buffer.clear()
    def close(self): self.closed = True

    def write(self, data):
        req = parse(data)
        self.request = req
        assert req['type'] == 'encaps_request'
        pk = unpack_bytes(req, 'ek', 1184)
        unpack_bytes(req, 'm', 32)
        ct, ss = self.kem.encaps(pk)
        sid = '0' * 32 if self.fault == 'session' else req['session']
        result = message('encaps_result', sid, ct=pack_bytes(ct), ss=pack_bytes(ss))
        if self.fault == 'length': result['ss'] = pack_bytes(b'short')
        self.buffer.extend(encode(result) + b'\r\n')
        return len(data)

    def read(self, count):
        chunk = self.buffer[:count]
        del self.buffer[:count]
        return bytes(chunk)


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.kem = NativeKem()

    def server(self, factory=None):
        events = []
        def emit(kind, **fields): events.append((kind, fields))
        server = BridgeServer(factory or (lambda: self.kem), port=0, emit=emit, timeout=2).start()
        self.assertTrue(server.ready.wait(3))
        self.assertIsNone(server.error)
        def cleanup():
            server.stop(); server.thread.join(3)
            self.assertFalse(server.thread.is_alive())
        self.addCleanup(cleanup)
        return server, events

    def test_real_kem_shared_secret(self):
        pk, sk = self.kem.keygen()
        ct, ss = self.kem.encaps(pk)
        self.assertEqual(ss, self.kem.decaps(ct, sk))
        bad = bytes([ct[0] ^ 1]) + ct[1:]
        self.assertNotEqual(ss, self.kem.decaps(bad, sk))

    def test_tcp_unicode_empty_large_and_fresh_sessions(self):
        server, events = self.server()
        for text in ['Xin chào 🔐\nDòng thứ hai', '', 'a' * MAX_TEXT]:
            self.assertEqual('VERIFIED', send_text(*server.address, text, kem=self.kem))
            self.assertEqual(text, [d['text'] for k, d in events if k == 'plaintext'][-1])
        ids = [d['session'] for k, d in events if k == 'session']
        self.assertEqual(len(set(ids)), 3)

    def test_modified_tag_rejected_then_valid_message(self):
        server, events = self.server()
        self.assertEqual('TAMPER_REJECTED', send_text(*server.address, 'Do not display', True, self.kem))
        self.assertFalse(any(k == 'plaintext' for k, _ in events))
        self.assertTrue(any(k == 'error' for k, _ in events))
        self.assertEqual('VERIFIED', send_text(*server.address, 'Recovered', kem=self.kem))

    def test_uart_path_end_to_end(self):
        fake = FakeUart(self.kem)
        backend = UartKem(None, transport=fake)
        server, events = self.server(lambda: backend)
        self.assertEqual('VERIFIED', send_text(*server.address, 'UART simulated', kem=self.kem))
        self.assertEqual('UART simulated', [d['text'] for k, d in events if k == 'plaintext'][0])
        self.assertNotIn('ss', fake.request)

    def test_uart_reports_mcu_time_separately(self):
        # Firmware gui so chu ky DWT; app phai tach thoi gian MCU khoi thoi gian vong UART.
        class TimedUart(FakeUart):
            def write(self, data):
                count = super().write(data)
                result = parse(bytes(self.buffer).strip())
                result.update(encaps_cycles=8_400_000, clock_hz=84_000_000)
                self.buffer[:] = encode(result) + b'\n'
                return count
        backend = UartKem(None, baud=115200, transport=TimedUart(self.kem))
        server, events = self.server(lambda: backend)
        self.assertEqual('VERIFIED', send_text(*server.address, 'timed', kem=self.kem))
        step = [d for k, d in events if k == 'step' and d['index'] == 1][0]
        self.assertAlmostEqual(step['mcu_ms'], 100.0)
        self.assertEqual((step['cycles'], step['clock_hz']), (8_400_000, 84_000_000))
        self.assertIn('MCU 100.00 ms', step['detail'])
        self.assertGreater(backend.last_stats['uart_wire_ms'], 250)  # ~3,3 KB o 115200 baud

    def test_uart_rejects_bad_timing_fields(self):
        pk, _ = self.kem.keygen()
        for bad in [{'encaps_cycles': '1', 'clock_hz': 84_000_000}, {'encaps_cycles': -1, 'clock_hz': 1},
                    {'encaps_cycles': 1}]:
            class BadTiming(FakeUart):
                def write(self, data, bad=bad):
                    count = super().write(data)
                    result = parse(bytes(self.buffer).strip()); result.update(bad)
                    self.buffer[:] = encode(result) + b'\n'
                    return count
            with self.subTest(bad=bad), self.assertRaises(ProtocolError):
                UartKem(None, transport=BadTiming(self.kem)).encaps(pk, '1' * 32)

    def test_uart_rejects_stale_session_and_bad_key_length(self):
        pk, _ = self.kem.keygen()
        for fault in ['session', 'length']:
            with self.subTest(fault=fault):
                backend = UartKem(None, transport=FakeUart(self.kem, fault))
                with self.assertRaises(ProtocolError): backend.encaps(pk, '1' * 32)

    def test_uart_cancel_and_timeout(self):
        class Silent(FakeUart):
            def write(self, data): return len(data)
        pk, _ = self.kem.keygen()
        backend = UartKem(None, timeout=0.01, transport=Silent(self.kem))
        with self.assertRaises(TimeoutError): backend.encaps(pk, '1' * 32)
        stop = threading.Event(); stop.set()
        with self.assertRaises(ConnectionError): backend.encaps(pk, '1' * 32, stop)

    def test_wrong_network_session(self):
        server, events = self.server()
        with socket.create_connection(server.address, timeout=2) as sock:
            hello = receive(sock)
            pk, _ = self.kem.keygen()
            send(sock, message('key_offer', 'f' * 32, ek=pack_bytes(pk)))
            self.assertEqual('error', receive(sock)['type'])
        self.assertFalse(any(k == 'plaintext' for k, _ in events))

    def test_fragmented_and_oversized_tcp(self):
        a, b = socket.socketpair(); a.settimeout(2); b.settimeout(2)
        self.addCleanup(a.close); self.addCleanup(b.close)
        raw = encode(message('hello', 'a' * 32))
        frame = struct.pack('!I', len(raw)) + raw
        def fragmented():
            for v in frame: a.sendall(bytes([v]))
        worker = threading.Thread(target=fragmented); worker.start()
        self.assertEqual('hello', receive(b)['type']); worker.join()
        a.sendall(struct.pack('!I', MAX_FRAME + 1))
        with self.assertRaises(ProtocolError): receive(b)

    def test_bad_json_and_base64(self):
        for raw in [b'{}', b'[]', b'{"v":1,"v":1}', b'{"v":true}', b'not json']:
            with self.subTest(raw=raw), self.assertRaises(ProtocolError): parse(raw)
        with self.assertRaises(ProtocolError): unpack_bytes({'x': '###'}, 'x')
        with self.assertRaises(ProtocolError): unpack_bytes({'x': pack_bytes(b'a')}, 'x', 32)

    def test_aead_binds_session_and_sequence(self):
        ss = bytes(range(32)); sid = '1' * 32
        cipher = AESGCM(aes_key(ss, sid)); nonce = bytes(12)
        encrypted = cipher.encrypt(nonce, b'example', aad(sid))
        with self.assertRaises(InvalidTag): cipher.decrypt(nonce, encrypted, aad('2' * 32))

    def test_interop_vector_file_matches_protocol(self):
        # File gui cho phia FPGA phai dung voi code hien tai va tu giai ma duoc.
        import hashlib, hmac, json
        import interop_vector
        stored = json.loads(interop_vector.OUTPUT.read_text(encoding='utf-8'))
        self.assertEqual(stored, interop_vector.build_vector())
        # HKDF tinh tay bang HMAC (RFC 5869), khong qua thu vien cryptography.
        salt, ikm = bytes.fromhex(stored['input']['session']), bytes.fromhex(stored['input']['ss_hex'])
        prk = hmac.new(salt, ikm, hashlib.sha256).digest()
        okm = hmac.new(prk, b'MLKEM-BRIDGE/1 AES-256-GCM\x01', hashlib.sha256).digest()
        self.assertEqual(okm.hex(), stored['hkdf_sha256']['okm_aes_key_hex'])
        frame = bytes.fromhex(stored['tcp']['frame_hex'])
        packet = parse(frame[4:])
        self.assertEqual(int.from_bytes(frame[:4], 'big'), len(frame) - 4)
        plain = AESGCM(okm).decrypt(unpack_bytes(packet, 'nonce', 12),
                                    unpack_bytes(packet, 'ciphertext'), aad(packet['session']))
        self.assertEqual(plain.decode('utf-8'), stored['input']['plaintext_utf8'])

    def test_disconnect_and_stop_do_not_hang(self):
        server, events = self.server()
        sock = socket.create_connection(server.address, timeout=2)
        receive(sock)
        server.stop(); sock.close(); server.thread.join(3)
        self.assertFalse(server.thread.is_alive())


if __name__ == '__main__': unittest.main(verbosity=2)
