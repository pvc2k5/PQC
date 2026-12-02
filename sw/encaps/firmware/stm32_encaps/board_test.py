"""Kiem tra UART that sau khi nap firmware.

  --self-test   doi chieu 25 vector NIST Encaps
  --pipeline    8 luot KeyGen PC -> Encaps UART -> Decaps PC
  --bench N     do N lan Encaps (chu ky MCU + thoi gian vong UART), xuat CSV/JSON cho bao cao
"""
import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import secrets
import statistics
import sys
import time
import serial
from serial.tools import list_ports

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/receiver_app'))
from protocol import encode, expect, message, pack_bytes, parse, unpack_bytes
from kem_backends import encaps_timing


def exchange(port, request, timeout=15):
    raw = encode(request) + b'\n'
    if port.write(raw) != len(raw):
        raise RuntimeError('UART ghi chua du goi')
    deadline = time.monotonic() + timeout
    data = bytearray()
    while time.monotonic() < deadline:
        byte = port.read(1)
        if byte == b'\n':
            result = parse(bytes(data))
            if result.get('type') == 'error':
                raise RuntimeError('STM32 bao loi: ' + str(result.get('code', 'ERROR')))
            return result
        data.extend(byte)
        if len(data) >= 4096:
            raise RuntimeError('Phan hoi UART qua dai')
    raise TimeoutError('Khong nhan duoc phan hoi. Kiem tra COM, TX/RX, GND, nguon va reset board.')


def encaps_vectors():
    """25 vector Encaps NIST ACVP: (tcId, ek, m, ct ky vong, ss ky vong)."""
    folder = ROOT / 'tests/acvp/ML-KEM-encapDecap-FIPS203'
    prompt = json.loads((folder / 'prompt.json').read_text())
    expected = json.loads((folder / 'expectedResults.json').read_text())
    answers = {(g['tgId'], t['tcId']): t for g in expected['testGroups'] for t in g['tests']}
    for group in prompt['testGroups']:
        if group['parameterSet'] != 'ML-KEM-768' or group['function'] != 'encapsulation':
            continue
        for case in group['tests']:
            answer = answers[group['tgId'], case['tcId']]
            yield (case['tcId'], bytes.fromhex(case['ek']), bytes.fromhex(case['m']),
                   bytes.fromhex(answer['c']), bytes.fromhex(answer['k']))


def summarize(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {'n': len(values), 'mean': statistics.fmean(values), 'median': statistics.median(values),
            'min': min(values), 'max': max(values),
            'stdev': statistics.stdev(values) if len(values) > 1 else 0.0}


def benchmark(port, count, baud, kem=None):
    """Do `count` lan Encaps tren thiet bi bang 25 khoa NIST (lap vong).

    Moi lan deu kiem tra ct/ss voi dap an NIST nen so lieu chi tinh cho ket qua dung.
    Neu co DLL PC (`kem`), do them Encaps cung khoa ek tren PC (m ngau nhien) de so sanh.
    """
    vectors = list(encaps_vectors())
    rows = []
    for index in range(count):
        tc, ek, m, ct_expected, ss_expected = vectors[index % len(vectors)]
        sid = secrets.token_hex(16)
        request = message('encaps_request', sid, ek=pack_bytes(ek), m=pack_bytes(m))
        start = time.perf_counter()
        result = exchange(port, request)
        roundtrip_ms = (time.perf_counter() - start) * 1000
        expect(result, 'encaps_result', sid)
        if (unpack_bytes(result, 'ct', 1088) != ct_expected or
                unpack_bytes(result, 'ss', 32) != ss_expected):
            raise RuntimeError(f'BENCH lan {index + 1} (tcId={tc}) FAIL: ket qua sai')
        timing = encaps_timing(result) or {}
        pc_ms = None
        if kem is not None:
            pc_start = time.perf_counter()
            kem.encaps(ek)
            pc_ms = (time.perf_counter() - pc_start) * 1000
        wire_bytes = len(encode(request)) + 1 + len(encode(result)) + 1
        rows.append({'lan': index + 1, 'tcId': tc, 'encaps_cycles': timing.get('cycles'),
                     'clock_hz': timing.get('clock_hz'), 'mcu_ms': timing.get('mcu_ms'),
                     'roundtrip_ms': roundtrip_ms, 'uart_bytes': wire_bytes,
                     'uart_wire_ms': wire_bytes * 10 * 1000 / baud, 'pc_encaps_ms': pc_ms})
        print(f"BENCH {index + 1}/{count}: MCU "
              f"{'-' if rows[-1]['mcu_ms'] is None else format(rows[-1]['mcu_ms'], '.2f')} ms, "
              f"vong UART {roundtrip_ms:.1f} ms")
    summary = {key: summarize([row[key] for row in rows])
               for key in ['encaps_cycles', 'mcu_ms', 'roundtrip_ms', 'uart_wire_ms', 'pc_encaps_ms']}
    return rows, summary


def rows_to_csv(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def print_bench_table(info, summary):
    """In bang tom tat dang Markdown de dan thang vao bao cao."""
    def cell(key, digits=2):
        s = summary.get(key)
        if not s:
            return '| - | - | - | - |'
        return f"| {s['mean']:.{digits}f} | {s['median']:.{digits}f} | {s['min']:.{digits}f} | {s['max']:.{digits}f} |"
    print(f"\nCau hinh: {info['board']} @ {info['clock_hz'] / 1e6:g} MHz, -{info.get('opt', '?')}, "
          f"UART {info.get('baud', '?')} baud")
    print('| Dai luong | Trung binh | Trung vi | Min | Max |')
    print('|---|---:|---:|---:|---:|')
    print('| Encaps tren MCU (chu ky) ' + cell('encaps_cycles', 0))
    print('| Encaps tren MCU (ms) ' + cell('mcu_ms'))
    print('| Vong UART day du (ms) ' + cell('roundtrip_ms'))
    print('| Thoi gian bit tren day UART, ly thuyet (ms) ' + cell('uart_wire_ms'))
    print('| Encaps tren PC, cung khoa ek (ms) ' + cell('pc_encaps_ms', 3))


def run(port_name, self_test, pipeline=False, bench=0, baud=115200):
    # Tai DLL truoc khi mo UART de bao thieu dependency ngay.
    kem = None
    if pipeline or bench:
        from kem_backends import NativeKem
        try:
            kem = NativeKem()
        except RuntimeError:
            if pipeline:
                raise
            print('Khong co DLL PC: bo qua cot so sanh Encaps tren PC.')
    started = datetime.now(timezone.utc)
    port_info = next((p for p in list_ports.comports() if p.device == port_name), None)
    sid = secrets.token_hex(16)
    with serial.Serial(port_name, baudrate=baud, timeout=0.1, write_timeout=2) as port:
        port.reset_input_buffer()
        info = exchange(port, message('ping', sid))
        expect(info, 'pong', sid)
        print('UART PING PASS:', info['board'], '| clock_hz=', info['clock_hz'], '| baud=', info.get('baud'),
              '| opt=', info.get('opt'), '| entropy=', info['entropy'])
        counts = 0
        pipeline_counts = 0
        if self_test:
            # Seed NIST chi dung kiem thu, khong dung thiet lap khoa thuc te.
            for tc, ek, m, ct_expected, ss_expected in encaps_vectors():
                sid = secrets.token_hex(16)
                request = message('encaps_request', sid, ek=pack_bytes(ek), m=pack_bytes(m))
                result = exchange(port, request)
                expect(result, 'encaps_result', sid)
                if (unpack_bytes(result, 'ct', 1088) != ct_expected or
                        unpack_bytes(result, 'ss', 32) != ss_expected):
                    raise RuntimeError(f'ACVP tcId={tc} FAIL')
                counts += 1
                print(f'ACVP Encaps {counts}/25 PASS')
            if counts != 25:
                raise RuntimeError('Khong tim du 25 vector Encaps')
        if pipeline:
            for index in range(8):
                # PC KeyGen/Decaps; chi Encaps duoc gui xuong thiet bi qua UART.
                pk, sk = kem.keygen()
                sid = secrets.token_hex(16)
                request = message('encaps_request', sid, ek=pack_bytes(pk),
                                  m=pack_bytes(secrets.token_bytes(32)))
                result = exchange(port, request)
                expect(result, 'encaps_result', sid)
                ct, ss = unpack_bytes(result, 'ct', 1088), unpack_bytes(result, 'ss', 32)
                recovered = kem.decaps(ct, sk)
                if not secrets.compare_digest(ss, recovered):
                    raise RuntimeError(f'PIPELINE {index + 1}/8 FAIL: khoa chung khong khop')
                pipeline_counts += 1
                print(f'PIPELINE PC KeyGen -> UART Encaps -> PC Decaps {pipeline_counts}/8 PASS')
        bench_rows, bench_summary = [], None
        if bench:
            bench_rows, bench_summary = benchmark(port, bench, baud, kem)
            print_bench_table(info, bench_summary)
        sid = secrets.token_hex(16)
        info = exchange(port, message('ping', sid))
        expect(info, 'pong', sid)
        report = {'source': 'Serial responses verified by board_test.py; hardware identity not independently verified',
                  'started_utc': started.isoformat(),
                  'finished_utc': datetime.now(timezone.utc).isoformat(), 'port': port_name,
                  'port_description': port_info.description if port_info else None,
                  'usb_vid': port_info.vid if port_info else None,
                  'usb_pid': port_info.pid if port_info else None,
                  'board_reported': info['board'], 'clock_hz': info['clock_hz'],
                  'uart_baud': baud, 'firmware_baud': info.get('baud'), 'optimization': info.get('opt'),
                  'entropy': info['entropy'], 'acvp_encaps_passed': counts,
                  'pipeline_passed': pipeline_counts,
                  'pipeline_roles': 'KeyGen/Decaps PC; Encaps UART device' if pipeline else None,
                  'bench_runs': len(bench_rows), 'bench_summary': bench_summary,
                  'arena_peak_bytes': info['arena_peak'], 'status': 'PASS'}
        # Moi lan chay co ten rieng; khong ghi de ket qua cu hoac log 25 vector bang ping.
        # COM ao cung co the tra loi: khong tu khang dinh cong nay la board vat ly.
        safe_port = ''.join(c if c.isalnum() else '_' for c in port_name)
        stamp = started.strftime('%Y%m%dT%H%M%S_%fZ')
        output = ROOT / 'build_artifacts/stm32_encaps' / f'uart_{safe_port}_{stamp}.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        if bench_rows:
            # CSV tung lan do (mo bang Excel de ve bieu do); ghi truoc file JSON tong hop.
            output.with_suffix('.csv').write_text(rows_to_csv(bench_rows), encoding='utf-8')
        output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print('Saved:', output)
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', help='Vi du COM17; khong tu chon cong UART cua EBAZ4205')
    parser.add_argument('--list', action='store_true', help='Liet ke cong COM, khong mo cong')
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--pipeline', action='store_true', help='8 luot KeyGen PC -> Encaps UART -> Decaps PC')
    parser.add_argument('--bench', type=int, default=0, metavar='N',
                        help='Do N lan Encaps, xuat CSV/JSON (goi y 100)')
    parser.add_argument('--baud', type=int, default=115200, help='Phai trung voi build.py --baud')
    args = parser.parse_args()
    sys.stdout.reconfigure(errors='replace')  # duong dan co dau tren console cp1252
    if args.bench < 0:
        parser.error('--bench phai >= 0')
    if args.list:
        for port in list_ports.comports(): print(port.device, port.description)
    elif args.port:
        try: run(args.port, args.self_test, args.pipeline, args.bench, args.baud)
        except (OSError, RuntimeError, TimeoutError, ValueError) as error:
            parser.exit(1, str(error) + '\n')
    else: parser.error('Can --port COMx hoac --list')
