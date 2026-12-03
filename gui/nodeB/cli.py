"""Dòng lệnh của Node B.

    python gui/nodeB/cli.py --port COMx ping
    python gui/nodeB/cli.py --port COMx self-test
    python gui/nodeB/cli.py --port COMx bench -n 100
    python gui/nodeB/cli.py --port COMx serve --host 0.0.0.0
    python gui/nodeB/cli.py --port COMx run --pk pk.bin --ct ct.bin --packet packet.json
"""
import argparse
import json
from pathlib import Path
import statistics
import sys
import time
from cryptography.exceptions import InvalidTag
from client import BoardError, NodeBClient, decrypt_file, read_public_key
from peer_protocol import DEFAULT_PEER_PORT
from peer_server import PeerServer

VECTORS = Path(__file__).with_name('acvp_encaps_768.json')


def load_vectors():
    data = json.loads(VECTORS.read_text(encoding='ascii'))
    encaps = [{k: v if k == 'tcId' else bytes.fromhex(v) for k, v in t.items()} for t in data['encaps']]
    checks = [(t['tcId'], bytes.fromhex(t['ek']), t['valid']) for t in data['key_checks']]
    return encaps, checks


def self_test(client):
    """Chạy mọi vector NIST, trả về (số Encaps đạt, số lần kiểm tra khóa đạt)."""
    encaps, checks = load_vectors()
    for case in encaps:
        result = client.encaps(case['ek'], case['m'])
        if (result.ciphertext, result.shared_secret) != (case['c'], case['k']):
            raise BoardError(f"NIST tcId {case['tcId']} mismatch")
    for tc, key, valid in checks:
        try:
            client.encaps(key, bytes(32))
            accepted = True
        except BoardError as exc:
            if 'INVALID_PK' not in str(exc):
                raise
            accepted = False
            client.connect()  # client tự đóng sau khi board trả lỗi nên phải kết nối lại
        if accepted != valid:
            raise BoardError(f'NIST key check tcId {tc} mismatch')
    return len(encaps), len(checks)


def bench(client, count):
    encaps, _ = load_vectors()
    board, total = [], []
    for index in range(count):
        case = encaps[index % len(encaps)]
        start = time.perf_counter()
        result = client.encaps(case['ek'], case['m'])
        total.append((time.perf_counter() - start) * 1000)
        if (result.ciphertext, result.shared_secret) != (case['c'], case['k']):
            raise BoardError('benchmark result mismatch')
        if result.board_ms is not None:
            board.append(result.board_ms)
    print('| Metric | Mean | Median | Min | Max |\n|---|---:|---:|---:|---:|')
    for name, values in (('Encaps on PS (ms)', board), ('UART round trip (ms)', total)):
        if values:
            print(f'| {name} | {statistics.fmean(values):.4f} | {statistics.median(values):.4f} '
                  f'| {min(values):.4f} | {max(values):.4f} |')


def run(client, args):
    result = client.encaps(read_public_key(args.pk))
    Path(args.ct).write_bytes(result.ciphertext)
    print(f'Wrote {args.ct}; send it to Node A.')
    input(f'Press Enter when {args.packet} from Node A is ready: ')
    try:
        print(decrypt_file(args.packet, result.shared_secret))
    except InvalidTag:
        raise BoardError('AES-GCM tag rejected; nothing was decrypted') from None


def serve(client, args):
    """Phục vụ Node A qua TCP cho đến khi bấm Ctrl+C."""
    server = PeerServer(client.encaps, lambda kind, **data: print(kind, data, flush=True),
                        args.host, args.tcp_port)
    print('Listening on {}:{}. Press Ctrl+C to stop.'.format(*server.address[:2]), flush=True)
    server.start()
    try:
        while not server.join(0.5):
            if not client.connected:
                server.stop()
                server.join(5)
                raise BoardError('board connection closed')
    except KeyboardInterrupt:
        server.stop()
        server.join(5)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', required=True)
    parser.add_argument('--baud', type=int, default=115200)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('ping')
    commands.add_parser('self-test')
    commands.add_parser('bench').add_argument('-n', type=int, default=100)
    handoff = commands.add_parser('run')
    handoff.add_argument('--pk', default='pk.bin')
    handoff.add_argument('--ct', default='ct.bin')
    handoff.add_argument('--packet', default='packet.json')
    listen = commands.add_parser('serve')
    listen.add_argument('--host', default='127.0.0.1')
    listen.add_argument('--tcp-port', type=int, default=DEFAULT_PEER_PORT)
    args = parser.parse_args(argv)
    if args.command == 'bench' and args.n < 1:
        parser.error('-n must be at least 1')
    client = NodeBClient(args.port, args.baud)
    try:
        client.connect()
        if args.command == 'ping':
            print('Node B protocol version', client.ping())
        elif args.command == 'self-test':
            print('NIST encaps %d/25, key checks %d/10 PASS' % self_test(client))
        elif args.command == 'bench':
            bench(client, args.n)
        elif args.command == 'serve':
            serve(client, args)
        else:
            run(client, args)
        return 0
    except (BoardError, OSError, ValueError) as exc:
        print('error:', exc, file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
