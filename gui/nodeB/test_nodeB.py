"""Test Node B. Mã C thật của firmware chạy trong DLL trên PC, hoặc với --qemu
thì chạy ELF Cortex-A9 trong bộ giả lập Zynq của Vitis.

    python gui/nodeB/test_nodeB.py
    python gui/nodeB/test_nodeB.py --qemu     (sau khi chạy vitis_workspace/mlkem_ps_nodeB/build.py)
"""
import contextlib
import ctypes as C
import io
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIRMWARE = ROOT / 'vitis_workspace/mlkem_ps_nodeB'
sys.path[:0] = [str(HERE), str(FIRMWARE)]
import build  # danh sách mã nguồn firmware, dùng chung với bản build Cortex-A9
import cli
from client import BoardError, NodeBClient, decrypt_file
from aes_service import encrypt_message
from cryptography.exceptions import InvalidTag
from protocol import Frame, FrameDecoder, encode_frame

USE_QEMU = '--qemu' in sys.argv
STUB = ('#include <stdint.h>\nstatic uint32_t t;uint32_t platform_ticks(void){t+=333;return t;}\n'
        'uint32_t platform_ticks_hz(void){return 333333U;}\n')


def compile_dll(folder):
    stub = Path(folder) / 'stub.c'
    stub.write_text(STUB, encoding='ascii')
    out = Path(folder) / 'nodeB.dll'
    command = ['gcc', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC', *build.DEFINES]
    for path in build.INCLUDES:
        command += ['-I', str(path)]
    subprocess.run([*command, *map(str, [*build.CORE, *build.LIBRARY]), str(stub), '-o', str(out)], check=True)
    return C.CDLL(str(out))


class HostSerial:
    """Cổng nối tiếp giả, đưa từng byte vào vòng lặp firmware trong DLL."""

    def __init__(self, lib, **_):
        self.lib, self.rx, self.output = lib, bytearray(), (C.c_uint8 * 1294)()
        self.timeout = self.write_timeout = 0
        lib.firmware_loop_init()

    def write(self, data):
        for byte in data:
            size = self.lib.firmware_loop_feed(byte, 0, self.output, 1294)
            self.rx += bytes(self.output[:size])
        return len(data)

    def read(self, count):
        chunk = bytes(self.rx[:count])
        del self.rx[:count]
        return chunk

    def reset_input_buffer(self):
        self.rx.clear()

    def close(self):
        pass


class SocketSerial:
    """Cổng nối tiếp giả, đi qua cổng TCP của UART1 giả lập."""

    def __init__(self, port, **_):
        self.sock = socket.create_connection(('127.0.0.1', port), 5)
        self.timeout = self.write_timeout = 0

    def write(self, data):
        self.sock.settimeout(self.write_timeout or None)
        self.sock.sendall(data)
        return len(data)

    def read(self, count):
        self.sock.settimeout(min(self.timeout or 0.1, 0.1))
        try:
            return self.sock.recv(count)
        except TimeoutError:
            return b''

    def close(self):
        self.sock.close()


def start_qemu():
    vitis = build.find_vitis(None)
    emulation = vitis / 'data/emulation'
    exe = next(emulation.glob('qemu_win/qemu/qemu-system-arm.exe'))
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    # Các giá trị SLCR này chính là giá trị Vitis dùng khi giả lập Zynq.
    slcr = [(0xf8000008, 0xDF0D), (0xf8000140, 0x00500801), (0xf800012c, 0x1ed044d), (0xf8000108, 0x1e008)]
    command = [str(exe), '-M', 'arm-generic-fdt-7series', '-dtb', str(emulation / 'dtbs/zynq/zynq-arm.dtb'),
               '-display', 'none', '-monitor', 'none', '-serial', 'null',
               '-serial', f'tcp:127.0.0.1:{port},server=on,wait=off',
               '-device', f"loader,file={(FIRMWARE / 'build/mlkem_ps_nodeB.elf').as_posix()},cpu-num=0"]
    for address, value in slcr:
        command += ['-device', f'loader,addr={address:#x},data={value:#x},data-len=4']
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)
    return process, port


class NodeBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.folder.cleanup)
        cls.lib = compile_dll(cls.folder.name)
        cls.lib.firmware_loop_feed.restype = C.c_size_t
        cls.lib.firmware_loop_feed.argtypes = [C.c_uint8, C.c_uint32, C.c_void_p, C.c_size_t]
        cls.qemu = None
        if USE_QEMU:
            cls.qemu, cls.port = start_qemu()
            cls.addClassCleanup(cls.qemu.kill)

    def client(self):
        if USE_QEMU:
            factory = lambda **kw: SocketSerial(type(self).port)
        else:
            factory = lambda **kw: HostSerial(self.lib)
        if getattr(self, '_client', None):
            self._client.close()  # mỗi lúc chỉ một nơi được giữ cổng
        client = self._client = NodeBClient('TEST', timeout_s=10, transport_factory=factory)
        client.connect()
        self.addCleanup(client.close)
        return client

    def keypair(self):
        # Phía Node A: KeyGen và Decaps của thư viện nhóm.
        pk, sk = (C.c_uint8 * 1184)(), (C.c_uint8 * 2400)()
        self.assertEqual(0, self.lib.mlkem768_keygen_internal(pk, sk, secrets.token_bytes(32), secrets.token_bytes(32)))
        return bytes(pk), bytes(sk)

    def decaps(self, ct, sk):
        key = (C.c_uint8 * 32)()
        self.assertEqual(0, self.lib.mlkem768_decaps(key, ct, sk))
        return bytes(key)

    def test_nist_vectors(self):
        self.assertEqual((25, 10), cli.self_test(self.client()))

    def test_full_exchange_with_node_a(self):
        client = self.client()
        for session in (1, 0xFFFFFFFF):
            pk, sk = self.keypair()
            result = client.encaps(pk)
            key = self.decaps(result.ciphertext, sk)
            self.assertEqual(result.shared_secret, key)
            self.assertNotIn(key.hex(), repr(result))
            packet = encrypt_message(key, 'Xin chào Node B 🔐', session).to_json()
            path = Path(self.folder.name) / 'packet.json'
            path.write_text(packet, encoding='utf-8')
            self.assertEqual('Xin chào Node B 🔐', decrypt_file(path, result.shared_secret))
            changed = packet.replace(f'"session_id":{session}', '"session_id":2')
            path.write_text(changed, encoding='utf-8')
            with self.assertRaises(InvalidTag):
                decrypt_file(path, result.shared_secret)

    def test_modified_ciphertext_gives_another_key(self):
        pk, sk = self.keypair()
        result = self.client().encaps(pk)
        bad = bytes([result.ciphertext[0] ^ 1]) + result.ciphertext[1:]
        self.assertNotEqual(result.shared_secret, self.decaps(bad, sk))

    def test_fresh_randomness(self):
        client, (pk, _) = self.client(), self.keypair()
        self.assertNotEqual(client.encaps(pk).shared_secret, client.encaps(pk).shared_secret)

    def test_errors_and_recovery(self):
        for command, payload, name in [(5, bytes(10), 'BAD_LENGTH'), (5, bytes(1280), 'BAD_LENGTH'),
                                       (1, b'x', 'BAD_LENGTH'), (2, bytes(64), 'UNSUPPORTED_COMMAND'),
                                       (5, b'\xff' * 1216, 'INVALID_PK')]:
            client = self.client()
            with self.subTest(command=command, size=len(payload)), self.assertRaisesRegex(BoardError, name):
                client._request(command, payload)
        client = self.client()
        wire = encode_frame(Frame(1, 9, b''))
        client._transport.write(b'noise\xa5' + wire[:-1] + bytes([wire[-1] ^ 1]))
        self.assertEqual(1, client.ping())

    def test_input_validation(self):
        client = self.client()
        for key, message in [(b'', None), (bytes(1183), None), (bytes(1184), b'x')]:
            with self.assertRaises(ValueError):
                client.encaps(key, message)

    def test_port_is_not_reconfigured_per_byte(self):
        changes = []

        class Counting(HostSerial):
            def __setattr__(self, name, value):
                if name == 'timeout':
                    changes.append(value)
                super().__setattr__(name, value)
        pk, _ = self.keypair()
        client = NodeBClient('TEST', transport_factory=lambda **kw: Counting(self.lib))
        client.connect()
        self.addCleanup(client.close)
        client.encaps(pk)
        self.assertLess(len(changes), 10)

    def test_silent_board_hits_deadline(self):
        class Silent(HostSerial):
            def write(self, data):
                return len(data)

            def read(self, count):
                time.sleep(self.timeout)
                return b''
        client = NodeBClient('TEST', timeout_s=0.3, transport_factory=lambda **kw: Silent(self.lib))
        start = time.monotonic()
        with self.assertRaisesRegex(BoardError, 'deadline'):
            client.connect()
        self.assertLess(time.monotonic() - start, 2)

    def test_bench_and_cli(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.bench(self.client(), 3)
        self.assertIn('Encaps on PS', output.getvalue())
        pk, sk = self.keypair()
        base = Path(self.folder.name)
        (base / 'pk.bin').write_bytes(pk)

        def node_a(_):  # Node A trả gói tin trong lúc dòng lệnh đang chờ
            key = self.decaps((base / 'ct.bin').read_bytes(), sk)
            (base / 'packet.json').write_text(encrypt_message(key, 'hello', 7).to_json(), encoding='utf-8')
        output = io.StringIO()
        with patch.object(cli, 'NodeBClient', lambda *a: self.client()), patch('builtins.input', node_a), \
                contextlib.redirect_stdout(output):
            code = cli.main(['--port', 'X', 'run', '--pk', str(base / 'pk.bin'), '--ct', str(base / 'ct.bin'),
                             '--packet', str(base / 'packet.json')])
        self.assertEqual((0, 'hello'), (code, output.getvalue().splitlines()[-1]))


if __name__ == '__main__':
    unittest.main(argv=[a for a in sys.argv if a != '--qemu'], verbosity=2)
