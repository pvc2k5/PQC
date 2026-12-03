"""Chạy toàn bộ test Node B với firmware STM32.

    python test_stm32_nodeB.py               mã firmware biên dịch trên PC
    python test_stm32_nodeB.py --port COM5   STM32 thật
"""
import argparse
import ctypes as C
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('stm32_nodeB_build', HERE / 'build.py')
stm32 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stm32)
sys.path.insert(0, str(stm32.REPO / 'gui/nodeB'))
import test_nodeB as base
from client import NodeBClient

PORT = None


class Stm32Tests(base.NodeBTests):
    """base.lib (sw/mlkem) đóng vai Node A, firmware STM32 đóng vai Node B."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if PORT:
            return
        stub = Path(cls.folder.name) / 'stub32.c'
        stub.write_text(base.STUB, encoding='ascii')
        dll = Path(cls.folder.name) / 'stm32_nodeB.dll'
        subprocess.run(['gcc', '-O2', *stm32.WARNINGS, '-shared', *stm32.include_flags(),
                        *map(str, stm32.PORTABLE), str(stub), '-o', str(dll)], check=True)
        cls.firmware = C.CDLL(str(dll))
        cls.firmware.firmware_loop_feed.restype = C.c_size_t
        cls.firmware.firmware_loop_feed.argtypes = [C.c_uint8, C.c_uint32, C.c_void_p, C.c_size_t]

    def client(self):
        if getattr(self, '_client', None):
            self._client.close()
        if PORT:
            client = NodeBClient(PORT, timeout_s=10)
        else:
            client = NodeBClient('TEST', timeout_s=10,
                                 transport_factory=lambda **kw: base.HostSerial(self.firmware))
        self._client = client
        client.connect()
        self.addCleanup(client.close)
        return client


if __name__ == '__main__':
    sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port')
    PORT = parser.parse_args().port
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Stm32Tests)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
