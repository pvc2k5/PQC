"""Giao thuc demo v1: TCP length-prefix, UART JSON-line, payload Base64."""
import base64
import binascii
import json
import socket
import struct
import time
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VERSION = 1
MAX_FRAME = 128 * 1024
MAX_TEXT = 64 * 1024
UART_LIMIT = 4096


class ProtocolError(ValueError):
    pass


def pack_bytes(value):
    return base64.b64encode(value).decode('ascii')


def unpack_bytes(message, field, length=None, maximum=MAX_FRAME):
    value = message.get(field)
    if not isinstance(value, str) or len(value) > 4 * ((maximum + 2) // 3):
        raise ProtocolError(f'Truong {field} khong hop le')
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProtocolError(f'Truong {field} khong phai Base64') from exc
    if len(decoded) > maximum or (length is not None and len(decoded) != length):
        raise ProtocolError(f'Sai kich thuoc {field}')
    return decoded


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ProtocolError('JSON trung ten truong')
        result[k] = v
    return result


def parse(raw):
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ProtocolError('JSON UTF-8 khong hop le') from exc
    if not isinstance(obj, dict) or type(obj.get('v')) is not int or obj['v'] != VERSION:
        raise ProtocolError('Sai phien ban giao thuc')
    return obj


def encode(obj):
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def message(kind, session, **fields):
    return dict(v=VERSION, type=kind, session=session, **fields)


def expect(obj, kind, session):
    if obj.get('type') != kind or obj.get('session') != session:
        raise ProtocolError('Sai loai goi, thu tu hoac ma phien')


def valid_session(value):
    if not isinstance(value, str) or len(value) != 32:
        raise ProtocolError('Ma phien phai la 32 ky tu hex')
    try:
        decoded = bytes.fromhex(value)
    except ValueError as exc:
        raise ProtocolError('Ma phien khong hop le') from exc
    if len(decoded) != 16 or value != decoded.hex():
        raise ProtocolError('Ma phien khong hop le')
    return value


def _read_exact(sock, count, deadline=None):
    data = bytearray()
    while len(data) < count:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Qua thoi gian nhan goi TCP')
            sock.settimeout(remaining)
        block = sock.recv(count - len(data))
        if not block:
            raise ConnectionError('Ket noi dong khi goi chua day du')
        data.extend(block)
    return bytes(data)


def receive(sock):
    timeout = sock.gettimeout()
    deadline = time.monotonic() + (timeout if timeout is not None else 20)
    try:
        size = struct.unpack('!I', _read_exact(sock, 4, deadline))[0]
        if not 0 < size <= MAX_FRAME:
            raise ProtocolError('Kich thuoc goi TCP vuot gioi han')
        return parse(_read_exact(sock, size, deadline))
    finally:
        sock.settimeout(timeout)


def send(sock, obj):
    raw = encode(obj)
    if not 0 < len(raw) <= MAX_FRAME:
        raise ProtocolError('Kich thuoc goi TCP vuot gioi han')
    sock.sendall(struct.pack('!I', len(raw)) + raw)


def aes_key(shared_secret, session):
    # Tach khoa AES theo ngu canh va phien; hai PC phai dung cung cong thuc.
    valid_session(session)
    if len(shared_secret) != 32:
        raise ProtocolError('Khoa chung ML-KEM phai dai 32 byte')
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(session),
                info=b'MLKEM-BRIDGE/1 AES-256-GCM').derive(shared_secret)


def aad(session):
    return ('MLKEM-BRIDGE/1|' + session + '|text|0').encode('ascii')
