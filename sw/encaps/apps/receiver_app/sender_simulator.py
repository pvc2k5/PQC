"""Phia gui demo: mo phong FPGA KeyGen/Decaps tren PC, TCP that."""
import argparse
import os
import socket
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from kem_backends import NativeKem
from protocol import (MAX_TEXT, ProtocolError, message, receive, send, expect,
                      valid_session, pack_bytes, unpack_bytes, aes_key, aad)


def send_text(host, port, text, tamper=False, kem=None):
    plain = text.encode('utf-8')
    if len(plain) > MAX_TEXT:
        raise ProtocolError('Van ban vuot 64 KiB UTF-8')
    kem = kem or NativeKem()
    pk, sk = kem.keygen()
    with socket.create_connection((host, port), timeout=20) as sock:
        hello = receive(sock)
        session = valid_session(hello.get('session'))
        expect(hello, 'hello', session)
        if hello.get('kem') != 'ML-KEM-768':
            raise ProtocolError('Sai thuat toan KEM')
        send(sock, message('key_offer', session, ek=pack_bytes(pk)))
        result = receive(sock)
        expect(result, 'kem_result', session)
        shared = kem.decaps(unpack_bytes(result, 'ct', 1088), sk)
        nonce = os.urandom(12)
        encrypted = AESGCM(aes_key(shared, session)).encrypt(nonce, plain, aad(session))
        if tamper:
            encrypted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
        send(sock, message('encrypted_text', session, seq=0, nonce=pack_bytes(nonce),
                           ciphertext=pack_bytes(encrypted)))
        reply = receive(sock)
        if reply.get('type') == 'error':
            if tamper:
                return 'TAMPER_REJECTED'
            raise ProtocolError('Phia nhan tu choi ban tin')
        expect(reply, 'ack', session)
        if reply.get('status') != 'verified' or reply.get('seq') != 0:
            raise ProtocolError('ACK khong hop le')
        if tamper:
            raise ProtocolError('Loi: ban ma bi sua lai duoc chap nhan')
        return 'VERIFIED'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--text', default='Xin chào! Đây là bản tin từ phía FPGA mô phỏng.')
    parser.add_argument('--tamper', action='store_true')
    args = parser.parse_args()
    print(send_text(args.host, args.port, args.text, args.tamper))
