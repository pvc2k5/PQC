"""Encaps tren UART that hoac tren PC de mo phong STM32."""
import ctypes as C
import os
from pathlib import Path
import threading
import time
import serial
from protocol import (ProtocolError, UART_LIMIT, encode, parse, expect, message,
                      pack_bytes, unpack_bytes)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LIBRARY = ROOT / 'build_artifacts/host/mlkem_api.dll'
_LOCK = threading.Lock()  # Backend C dung chung workspace, khong reentrant.


def encaps_timing(obj):
    """Doc thoi gian Encaps do tren MCU (DWT) neu firmware co gui; None neu khong co.

    Tra ve dict {cycles, clock_hz, mcu_ms}. Firmware cu khong co truong nay van dung duoc.
    """
    cycles, clock = obj.get('encaps_cycles'), obj.get('clock_hz')
    if cycles is None and clock is None:
        return None
    if (type(cycles) is not int or type(clock) is not int or
            not 0 <= cycles < 2 ** 32 or not 0 <= clock <= 1_000_000_000):
        raise ProtocolError('Truong do thoi gian cua STM32 khong hop le')
    return {'cycles': cycles, 'clock_hz': clock,
            'mcu_ms': cycles * 1000 / clock if clock and cycles else None}


class NativeKem:
    last_stats = None  # PC khong co so do chu ky rieng; bridge tu do thoi gian

    def __init__(self, library=None):
        path = Path(library or DEFAULT_LIBRARY).resolve()
        if not path.is_file():
            raise RuntimeError('Thieu ML-KEM DLL. Chay python tests/host/verify_acvp.py tai project goc.')
        self.lib = C.CDLL(str(path))
        self.buf = C.c_uint8
        pointer = C.POINTER(self.buf)
        for name, count in [('mlkem_keygen', 4), ('mlkem_encaps', 4), ('mlkem_decaps', 3)]:
            fn = getattr(self.lib, name)
            fn.argtypes = [pointer] * count
            fn.restype = C.c_int

    def array(self, data):
        return (self.buf * len(data)).from_buffer_copy(data)

    def keygen(self):
        pk, sk = (self.buf * 1184)(), (self.buf * 2400)()
        # Demo dung entropy he dieu hanh, khong dung seed test co dinh.
        with _LOCK:
            rc = self.lib.mlkem_keygen(pk, sk, self.array(os.urandom(32)), self.array(os.urandom(32)))
        if rc:
            raise ProtocolError('ML-KEM KeyGen that bai')
        return bytes(pk), bytes(sk)

    def encaps(self, pk, session=None, cancel=None):
        if len(pk) != 1184:
            raise ProtocolError('Khoa cong khai phai dai 1184 byte')
        ct, ss = (self.buf * 1088)(), (self.buf * 32)()
        with _LOCK:
            rc = self.lib.mlkem_encaps(ct, ss, self.array(pk), self.array(os.urandom(32)))
        if rc:
            raise ProtocolError('ML-KEM tu choi khoa cong khai')
        return bytes(ct), bytes(ss)

    def decaps(self, ct, sk):
        if len(ct) != 1088 or len(sk) != 2400:
            raise ProtocolError('Sai kich thuoc dau vao Decaps')
        ss = (self.buf * 32)()
        with _LOCK:
            rc = self.lib.mlkem_decaps(ss, self.array(ct), self.array(sk))
        if rc:
            raise ProtocolError('ML-KEM Decaps that bai')
        return bytes(ss)

    def close(self):
        pass


class UartKem:
    def __init__(self, port, baud=115200, timeout=15, transport=None):
        self.timeout = timeout
        self.baud = baud
        self.last_stats = None
        self.serial = transport or serial.Serial(port, baudrate=baud, timeout=0.1, write_timeout=2)

    def encaps(self, pk, session, cancel=None):
        if len(pk) != 1184:
            raise ProtocolError('Khoa cong khai phai dai 1184 byte')
        # F411 khong co RNG phan cung. PC cap m moi; MCU thuc hien Encaps.
        # Ban F405 dung cung giao thuc. m/ss chi di tren UART cuc bo tin cay.
        request = encode(message('encaps_request', session, ek=pack_bytes(pk),
                                 m=pack_bytes(os.urandom(32)))) + b'\n'
        self.last_stats = None
        self.serial.reset_input_buffer()
        started = time.perf_counter()
        if self.serial.write(request) != len(request):
            raise ProtocolError('UART ghi chua du goi')
        raw = bytearray()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                raise ConnectionError('Da dung nhan')
            chunk = self.serial.read(1)
            if not chunk:
                continue
            if chunk == b'\n':
                obj = parse(bytes(raw))
                if obj.get('type') == 'error':
                    if 'session' in obj and obj['session'] != session:
                        raise ProtocolError('STM32 tra loi sai phien')
                    codes = {'BAD_REQUEST', 'ENTROPY_REQUIRED', 'BAD_ENCODING', 'ENCAPS_FAILED', 'UART_FRAME'}
                    code = obj.get('code')
                    raise ProtocolError('STM32: ' + (code if isinstance(code, str) and code in codes else 'ERROR'))
                expect(obj, 'encaps_result', session)
                result = (unpack_bytes(obj, 'ct', 1088), unpack_bytes(obj, 'ss', 32))
                # Tach thoi gian: tong vong UART = truyen yeu cau + Encaps tren MCU + truyen ket qua.
                total_ms = (time.perf_counter() - started) * 1000
                timing = encaps_timing(obj) or {}
                wire_bytes = len(request) + len(raw) + 1
                self.last_stats = {
                    'roundtrip_ms': total_ms, 'mcu_ms': timing.get('mcu_ms'),
                    'cycles': timing.get('cycles'), 'clock_hz': timing.get('clock_hz'),
                    'uart_bytes': wire_bytes,
                    # 8N1: 10 bit tren day cho moi byte.
                    'uart_wire_ms': wire_bytes * 10 * 1000 / self.baud if self.baud else None}
                return result
            raw.extend(chunk)
            if len(raw) >= UART_LIMIT:
                raise ProtocolError('Goi UART qua dai')
        raise TimeoutError('STM32 khong tra loi trong thoi gian cho')

    def close(self):
        self.serial.close()
