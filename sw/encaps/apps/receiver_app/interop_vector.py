"""Sinh vector kiem tra tuong thich cho phia FPGA/PS (may gui).

Phia gui viet bang ngon ngu/thu vien khac van phai ra DUNG cac byte trong file
interop_vector.json khi dung cung dau vao co dinh. Neu khop, HKDF, AAD, AES-GCM
va dong goi TCP cua hai ben tuong thich; con lai chi la ghep noi mang.

    python apps\\receiver_app\\interop_vector.py           # in va ghi lai file JSON
    python apps\\receiver_app\\interop_vector.py --check   # chi kiem tra file JSON hien co
"""
import argparse
import json
from pathlib import Path
import struct
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from protocol import aad, aes_key, encode, message, pack_bytes

OUTPUT = Path(__file__).resolve().with_name('interop_vector.json')
# Dau vao CO DINH chi de doi chieu; khong bao gio dung lai trong phien that.
SS = bytes(range(32))
SESSION = '00112233445566778899aabbccddeeff'
NONCE = bytes.fromhex('a0a1a2a3a4a5a6a7a8a9aaab')
TEXT = 'Xin chào từ phía FPGA! ML-KEM-768 + AES-256-GCM'


def build_vector():
    key = aes_key(SS, SESSION)
    plain = TEXT.encode('utf-8')
    sealed = AESGCM(key).encrypt(NONCE, plain, aad(SESSION))
    packet = message('encrypted_text', SESSION, seq=0, nonce=pack_bytes(NONCE),
                     ciphertext=pack_bytes(sealed))
    raw = encode(packet)
    return {
        'muc_dich': 'Doi chieu HKDF, AAD, AES-256-GCM va khung TCP giua phia FPGA va phia nhan',
        'canh_bao': 'Dau vao co dinh chi de kiem thu; phien that phai dung ss tu Decaps va nonce ngau nhien',
        'input': {
            'ss_hex': SS.hex(), 'session': SESSION, 'nonce_hex': NONCE.hex(),
            'plaintext_utf8': TEXT, 'plaintext_hex': plain.hex()},
        'hkdf_sha256': {
            'ikm': 'ss (32 byte)', 'salt_hex': SESSION, 'info_ascii': 'MLKEM-BRIDGE/1 AES-256-GCM',
            'length': 32, 'okm_aes_key_hex': key.hex()},
        'aes_256_gcm': {
            'aad_ascii': aad(SESSION).decode('ascii'),
            'ciphertext_hex': sealed[:-16].hex(), 'tag_hex': sealed[-16:].hex(),
            'ciphertext_with_tag_base64': pack_bytes(sealed)},
        'tcp': {
            'json': raw.decode('ascii'),
            'length_prefix_hex': struct.pack('!I', len(raw)).hex(),
            'frame_hex': (struct.pack('!I', len(raw)) + raw).hex()},
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='Chi kiem tra file JSON, khong ghi')
    args = parser.parse_args()
    vector = build_vector()
    text = json.dumps(vector, indent=2, ensure_ascii=False) + '\n'
    if args.check:
        stored = json.loads(OUTPUT.read_text(encoding='utf-8'))
        raise SystemExit(0 if stored == vector else 'interop_vector.json KHONG khop voi protocol.py')
    OUTPUT.write_text(text, encoding='utf-8')
    print(text, end='')
