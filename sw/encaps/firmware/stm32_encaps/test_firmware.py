"""Kiem thu phan C dung chung tren PC; khong gia vo da chay UART/CPU STM32."""
import base64
import ctypes as C
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io
from build import COMMON, PORTABLE, ROOT, SOURCES
import ascii_build  # build.py da them tools/ vao sys.path

sys.path.insert(0, str(ROOT / 'apps/receiver_app'))
from kem_backends import NativeKem, UartKem
from receiver_server import BridgeServer
from sender_simulator import send_text
from protocol import ProtocolError, encode, message, pack_bytes, parse

OUT = ROOT / 'build_artifacts/stm32_encaps/host'
SID = '0123456789abcdef' * 2


def vectors():
    folder = ROOT / 'tests/acvp/ML-KEM-encapDecap-FIPS203'
    prompt = json.loads((folder / 'prompt.json').read_text())
    expected = json.loads((folder / 'expectedResults.json').read_text())
    answers = {(g['tgId'], t['tcId']): t for g in expected['testGroups'] for t in g['tests']}
    for group in prompt['testGroups']:
        if group['parameterSet'] == 'ML-KEM-768':
            for case in group['tests']:
                yield group['function'], case, answers[group['tgId'], case['tcId']]


class Rx(C.Structure):
    _fields_ = [('bytes', C.c_ubyte * 4096), ('used', C.c_size_t),
                ('last_us', C.c_uint32), ('dropping', C.c_int)]


class Firmware:
    def __init__(self):
        OUT.mkdir(parents=True, exist_ok=True)
        # Build o ban sao ASCII neu duong dan du an co dau (GCC Windows doc sai Unicode).
        base = ascii_build.build_root(ROOT, SOURCES)
        stage = base / 'build_artifacts/stm32_encaps/host'
        stage.mkdir(parents=True, exist_ok=True)
        dll = stage / 'stm32_encaps.dll'
        built = ascii_build.run(['gcc', *COMMON, '-shared',
                                 *[base / 'firmware/stm32_encaps' / name for name in PORTABLE],
                                 '-o', dll], base)
        if built.returncode:
            raise RuntimeError(built.stdout + built.stderr)
        self.lib = C.CDLL(str(dll))
        self.lib.bridge_handle.argtypes = [C.c_char_p, C.c_size_t, C.c_void_p, C.c_size_t]
        self.lib.bridge_handle.restype = C.c_size_t
        self.lib.stm32_arena_peak.restype = C.c_size_t
        self.lib.bridge_rx_push.argtypes = [C.POINTER(Rx), C.c_ubyte, C.c_int, C.c_uint32]
        self.lib.bridge_rx_push.restype = C.c_int

    def raw(self, data):
        result = C.create_string_buffer(2048)
        size = self.lib.bridge_handle(data, len(data), result, len(result))
        assert 0 < size < 2048 and result.raw[size - 1:size] == b'\n'
        return result.raw[:size]

    def request(self, obj):
        return parse(self.raw(encode(obj)))


class FirmwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.firmware = Firmware()
        cls.cases = list(vectors())
        cls.sample = next(t for kind, t, _ in cls.cases if kind == 'encapsulation')

    def req(self):
        return message('encaps_request', SID, ek=pack_bytes(bytes.fromhex(self.sample['ek'])),
                       m=pack_bytes(bytes.fromhex(self.sample['m'])))

    def test_acvp_all_25_encaps_and_10_key_checks(self):
        counts = [0, 0]
        for kind, case, expected in self.cases:
            if kind not in ('encapsulation', 'encapsulationKeyCheck'):
                continue
            with self.subTest(kind=kind, tc=case['tcId']):
                request = message('encaps_request', SID, ek=pack_bytes(bytes.fromhex(case['ek'])),
                                  m=pack_bytes(bytes.fromhex(case.get('m', '00' * 32))))
                result = self.firmware.request(request)
                if kind == 'encapsulation':
                    self.assertEqual(result['type'], 'encaps_result')
                    self.assertEqual(base64.b64decode(result['ct']), bytes.fromhex(expected['c']))
                    self.assertEqual(base64.b64decode(result['ss']), bytes.fromhex(expected['k']))
                    # Truong do thoi gian luon co; tren host khong co DWT nen bang 0.
                    self.assertEqual((result['encaps_cycles'], result['clock_hz']), (0, 0))
                    counts[0] += 1
                else:
                    self.assertEqual(result['type'] == 'encaps_result', expected['testPassed'])
                    counts[1] += 1
        self.assertEqual(counts, [25, 10])
        self.assertLessEqual(self.firmware.lib.stm32_arena_peak(), 32768)

    def test_ping_and_no_entropy_fallback(self):
        result = self.firmware.request(message('ping', SID))
        self.assertEqual((result['type'], result['entropy']), ('pong', 'pc-os-urandom'))
        # Ban host khong co clock MCU; firmware that bao 84/168/16 MHz theo build.
        self.assertEqual((result['clock_hz'], result['baud'], result['opt'], result['arena_bytes']),
                         (0, 115200, 'host', 32768))
        request = self.req(); del request['m']
        self.assertEqual(self.firmware.request(request)['code'], 'ENTROPY_REQUIRED')

    def test_parser_rejects_ambiguous_or_truncated_input(self):
        good = encode(self.req())
        invalid = [b'{}', b'[]', good + b'{}', good[:-1] + b',"v":1}',
                   good.replace(b'"v":1', b'"v":true'), good.replace(b'"v":1', b'"v":1.0'),
                   good.replace(b'"v":1', b'"v":11'), good[:-1] + b',}',
                   good.replace(SID.encode(), b'A' * 32), good.replace(b'"type"', b'"ty\\u0070e"'),
                   good[:-1] + b',"extra":"x"}', b' ' * 4097, good[:20] + b'\0' + good[21:]]
        for raw in invalid:
            with self.subTest(raw=raw[:30]):
                result = parse(self.firmware.raw(raw))
                self.assertEqual(result['type'], 'error')
                self.assertNotIn('ss', result)
        # Moi vi tri cat ngang deu phai bi tu choi; vector day du phai phuc hoi.
        for length in range(len(good)):
            self.assertEqual(parse(self.firmware.raw(good[:length]))['type'], 'error')
        self.assertEqual(parse(self.firmware.raw(good))['type'], 'encaps_result')

    def test_base64_strict_padding_length_and_alphabet(self):
        original = self.req()
        for field in ['ek', 'm']:
            value = original[field]
            alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
            # Hai input deu du 2 byte o nhom cuoi; 2 bit thap truoc '=' phai bang 0.
            wrong_pad_bits = value[:-2] + alphabet[alphabet.index(value[-2]) + 1] + '='
            for bad in [value[:-1], value + '=', value[:-1] + 'A', '#' + value[1:], wrong_pad_bits,
                        value[:40] + '\n' + value[40:], pack_bytes(b'wrong')]:
                request = dict(original); request[field] = bad
                with self.subTest(field=field, value=bad[:10]):
                    self.assertEqual(self.firmware.request(request)['type'], 'error')

    def test_output_bounds_and_random_input(self):
        good = encode(self.req())
        for capacity in [0, 1, 100, 2047, 2048]:
            memory = (C.c_ubyte * (capacity + 32))(*([0xA5] * (capacity + 32)))
            result = self.firmware.lib.bridge_handle(good, len(good), memory, capacity)
            self.assertEqual(bytes(memory[capacity:]), b'\xa5' * 32)
            self.assertEqual(result > 0, capacity >= 2048)
        rng = random.Random(411405)
        for _ in range(500):
            result = parse(self.firmware.raw(rng.randbytes(rng.randrange(0, 4097))))
            self.assertEqual(result['type'], 'error')

    def test_uart_framing_overflow_error_timeout_and_recovery(self):
        rx = Rx(); clock = 0
        def push(data, error=0, step=100):
            nonlocal clock
            events = []
            for byte in data:
                clock = (clock + step) & 0xffffffff
                status = self.firmware.lib.bridge_rx_push(C.byref(rx), byte, error, clock)
                if status:
                    events.append((status, bytes(rx.bytes[:rx.used])))
                    rx.used = 0
            return events
        good = encode(message('ping', SID))
        self.assertEqual(push(good + b'\r\n'), [(1, good + b'\r')])
        self.assertEqual(push(b'x' * 4096 + b'\n'), [(-1, b'')])
        self.assertEqual(push(b'x' * 4095 + b'\n'), [(1, b'x' * 4095)])
        push(b'prefix'); self.assertEqual(push(b'broken\n', step=600000), [(-1, b'')])
        push(b'bad', error=1); self.assertEqual(push(b'\n'), [(-1, b'')])
        clock = 0xffffff00
        self.assertEqual(push(good + b'\n'), [(1, good)])

    def test_app_tcp_to_real_c_firmware_and_tamper(self):
        firmware = self.firmware
        class SerialAdapter:
            # Thay day UART bang buffer, nhung xu ly Encaps bang C firmware that.
            def __init__(self): self.buffer = bytearray(); self.seeds = []
            def reset_input_buffer(self): self.buffer.clear()
            def close(self): pass
            def write(self, data):
                self.seeds.append(parse(data)['m'])
                self.buffer.extend(firmware.raw(data)); return len(data)
            def read(self, n):
                chunk = bytes(self.buffer[:n]); del self.buffer[:n]; return chunk
        wire = SerialAdapter(); kem = NativeKem(); events = []
        server = BridgeServer(lambda: UartKem(None, transport=wire), port=0,
                              emit=lambda kind, **fields: events.append((kind, fields)), timeout=3).start()
        try:
            self.assertTrue(server.ready.wait(3)); self.assertIsNone(server.error)
            self.assertEqual(send_text(*server.address, 'STM32 C firmware - Xin chào!', kem=kem), 'VERIFIED')
            self.assertEqual(send_text(*server.address, 'Must not appear', tamper=True, kem=kem), 'TAMPER_REJECTED')
            texts = [v['text'] for kind, v in events if kind == 'plaintext']
            self.assertEqual(texts, ['STM32 C firmware - Xin chào!'])
            self.assertEqual(len(set(wire.seeds)), 2)
        finally:
            server.stop(); server.thread.join(4)
        self.assertFalse(server.thread.is_alive())

    def test_app_reports_firmware_error(self):
        class ErrorUart:
            def reset_input_buffer(self):
                self.buffer = bytearray(encode(message('error', SID, code='ENTROPY_REQUIRED')) + b'\n')
            def write(self, data): return len(data)
            def read(self, n):
                data = bytes(self.buffer[:n]); del self.buffer[:n]; return data
        with self.assertRaisesRegex(ProtocolError, 'ENTROPY_REQUIRED'):
            UartKem(None, transport=ErrorUart()).encaps(bytes(1184), SID)

    def test_board_probe_vectors_pipeline_and_failed_secret(self):
        import board_test as probe
        firmware = self.firmware
        class SimulatedSerial:
            def __init__(self, corrupt=False):
                self.buffer = bytearray(); self.corrupt = corrupt; self.seeds = []
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def reset_input_buffer(self): self.buffer.clear()
            def write(self, raw):
                request = parse(raw)
                if request['type'] == 'encaps_request': self.seeds.append(request['m'])
                response = parse(firmware.raw(raw))
                if self.corrupt and response['type'] == 'encaps_result':
                    secret = bytearray(base64.b64decode(response['ss'])); secret[0] ^= 1
                    response['ss'] = pack_bytes(secret)
                self.buffer.extend(encode(response) + b'\n')
                return len(raw)
            def read(self, n):
                raw = bytes(self.buffer[:n]); del self.buffer[:n]; return raw
        wire = SimulatedSerial()
        # Khong tao file mang ten UART that tu kiem thu gia lap.
        with patch.object(probe.serial, 'Serial', return_value=wire), \
             patch.object(probe.list_ports, 'comports', return_value=[]), \
             patch.object(Path, 'write_text') as saved, redirect_stdout(io.StringIO()):
            report = probe.run('SIMULATED', self_test=True, pipeline=True)
            self.assertEqual((report['acvp_encaps_passed'], report['pipeline_passed']), (25, 8))
            self.assertEqual(report['board_reported'], 'host-test')
            self.assertIn('not independently verified', report['source'])
            self.assertEqual(len(set(wire.seeds[-8:])), 8)
            stored = json.loads(saved.call_args.args[0])
            self.assertEqual(stored['status'], 'PASS')
            self.assertIn('started_utc', stored)
        for self_test, pipeline, bench in [(True, False, 0), (False, True, 0), (False, False, 3)]:
            with self.subTest(self_test=self_test, pipeline=pipeline, bench=bench), \
                 patch.object(probe.serial, 'Serial', return_value=SimulatedSerial(corrupt=True)), \
                 patch.object(probe.list_ports, 'comports', return_value=[]), \
                 patch.object(Path, 'write_text') as saved, redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'FAIL'):
                    probe.run('SIMULATED', self_test=self_test, pipeline=pipeline, bench=bench)
                saved.assert_not_called()

    def test_probe_benchmark_writes_csv_and_summary(self):
        import board_test as probe
        firmware = self.firmware
        class TimedSerial:
            # Gia lap firmware MCU gui so chu ky DWT: 5 000 000 chu ky @ 84 MHz.
            def __init__(self): self.buffer = bytearray()
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def reset_input_buffer(self): self.buffer.clear()
            def write(self, raw):
                response = parse(firmware.raw(raw))
                if response['type'] == 'encaps_result':
                    response.update(encaps_cycles=5_000_000, clock_hz=84_000_000)
                self.buffer.extend(encode(response) + b'\n'); return len(raw)
            def read(self, n):
                raw = bytes(self.buffer[:n]); del self.buffer[:n]; return raw
        printed = io.StringIO()
        with patch.object(probe.serial, 'Serial', return_value=TimedSerial()), \
             patch.object(probe.list_ports, 'comports', return_value=[]), \
             patch.object(Path, 'write_text') as saved, redirect_stdout(printed):
            report = probe.run('SIMULATED', self_test=False, bench=30, baud=460800)
        self.assertEqual(report['bench_runs'], 30)
        summary = report['bench_summary']
        self.assertEqual(summary['encaps_cycles']['mean'], 5_000_000)
        self.assertAlmostEqual(summary['mcu_ms']['median'], 5_000_000 / 84_000)
        self.assertEqual(summary['pc_encaps_ms']['n'], 30)
        self.assertEqual(report['uart_baud'], 460800)
        # File CSV (30 dong + tieu de) ghi truoc, JSON tong hop ghi sau cung.
        csv_text, json_text = saved.call_args_list[0].args[0], saved.call_args_list[-1].args[0]
        self.assertEqual(len(csv_text.strip().splitlines()), 31)
        self.assertEqual(json.loads(json_text)['bench_runs'], 30)
        self.assertIn('| Encaps tren MCU (ms) |', printed.getvalue())


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FirmwareTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {'platform': 'Windows host GCC; NOT STM32', 'tests_run': result.testsRun,
              'status': 'PASS' if result.wasSuccessful() else 'FAIL',
              'arena_peak_bytes': FirmwareTests.firmware.lib.stm32_arena_peak(),
              'hardware_uart_tested': False}
    (OUT / 'test_result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    sys.exit(0 if result.wasSuccessful() else 1)
