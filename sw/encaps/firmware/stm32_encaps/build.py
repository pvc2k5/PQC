"""Build Cortex-M4 rieng; khong sua BSP/Vitis va khong tu nap board.

Tuy chon chinh (mac dinh la cau hinh nhanh nhat da kiem tra duoc bang compiler):
  --clock pll|hsi   PLL 84 MHz (F411) / 168 MHz (F405), hoac HSI 16 MHz an toan
  --baud N          toc do UART; app/probe phai dung cung gia tri
  --uart usart1|usart2  USART1 PA9/PA10 (mac dinh) hoac USART2 PA2/PA3
  --opt Os|O2|O3    muc toi uu cua GCC; ghi vao ping de doi chieu khi do
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import ascii_build  # noqa: E402  (GCC khong doc duoc duong dan co dau tren Windows)

# Duong dan include tuong doi voi thu muc build (ROOT hoac ban sao ASCII cua ROOT).
COMMON = ['-std=gnu11', '-Os', '-Wall', '-Wextra', '-Werror', '-I', 'firmware/stm32_encaps']
PORTABLE = ['encaps_service.c', 'arena.c', 'kem_backend.c']
# Cac thu muc can sao chep khi phai build o thu muc tam ASCII.
SOURCES = ['firmware/stm32_encaps', 'third_party/mlkem-native/upstream/mlkem']
CLOCKS = {('f411', 'pll'): 84000000, ('f405', 'pll'): 168000000,
          ('f411', 'hsi'): 16000000, ('f405', 'hsi'): 16000000}
# APB1 (USART2) la 42 MHz khi bat PLL, 16 MHz khi chay HSI.
PCLK1 = {'pll': 42000000, 'hsi': 16000000}
# USART1 nam tren APB2 (84 MHz khi bat PLL), USART2 tren APB1.
UART_PCLK = {('usart1', 'pll'): 84000000, ('usart1', 'hsi'): 16000000,
             ('usart2', 'pll'): 42000000, ('usart2', 'hsi'): 16000000}
UART_PINS = {'usart1': 'USART1 PA9 TX / PA10 RX', 'usart2': 'USART2 PA2 TX / PA3 RX'}


def find_compiler(explicit):
    candidates = [explicit, os.environ.get('ARM_GCC'), shutil.which('arm-none-eabi-gcc'),
                  r'F:\Xilinx\Vitis\2022.2\gnu\aarch32\nt\gcc-arm-none-eabi\bin\arm-none-eabi-gcc.exe']
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    raise SystemExit('Thieu arm-none-eabi-gcc. Truyen --compiler DUONG_DAN_GCC hoac dat ARM_GCC.')


def baud_error(clock, baud, uart='usart1'):
    """Sai so baud (%) voi USART OVER8=0: BRR = round(PCLK / baud)."""
    pclk = UART_PCLK[uart, clock]
    brr = (pclk + baud // 2) // baud
    if not 16 <= brr <= 0xFFFF:
        raise SystemExit(f'Baud {baud} khong dat duoc voi PCLK {pclk} Hz')
    return (pclk / brr - baud) / baud * 100


def build(board, compiler, clock='pll', baud=115200, opt='O2', uart='usart1'):
    error = baud_error(clock, baud, uart)
    if abs(error) > 2.0:
        raise SystemExit(f'Sai so baud {error:+.2f}% qua lon (>2%); chon baud khac')
    base = ascii_build.build_root(ROOT, SOURCES)
    src = base / 'firmware/stm32_encaps'
    out = base / 'build_artifacts/stm32_encaps' / board
    out.mkdir(parents=True, exist_ok=True)
    final = ROOT / 'build_artifacts/stm32_encaps' / board
    logs = []
    def run(args):
        result = ascii_build.run(args, base)
        logs.append(subprocess.list2cmdline(ascii_build.args_for(args, base)) + '\n'
                    + result.stdout + result.stderr)
        (out / 'build.log').write_text('\n'.join(logs), encoding='utf-8')
        if result.returncode:
            raise SystemExit(result.stdout + result.stderr)
        return result.stdout

    # -O sau cung tren dong lenh GCC co hieu luc, nen -O{opt} ghi de -Os cua COMMON.
    flags = COMMON + [f'-{opt}', '-mcpu=cortex-m4', '-mthumb', '-mfloat-abi=soft',
                      '-ffunction-sections', '-fdata-sections', '-fstack-usage', '-fno-common',
                      f'-DBRIDGE_{board.upper()}', f'-DBRIDGE_BAUD={baud}U',
                      f'-DBRIDGE_OPT_{opt.upper()}']
    if clock == 'pll':
        flags.append('-DBRIDGE_CLOCK_PLL')
    if uart == 'usart1':
        flags.append('-DBRIDGE_UART_USART1')
    objects = []
    for name in PORTABLE + ['main.c', 'startup.c']:
        obj = out / (Path(name).stem + '.o')
        run([compiler, *flags, '-c', src / name, '-o', obj])
        objects.append(obj)
    elf = out / 'mlkem_bridge.elf'
    run([compiler, *flags, '-nostartfiles', '--specs=nosys.specs', '-T', src / 'stm32.ld',
         '-Wl,--gc-sections', f'-Wl,-Map={ascii_build.rel(out / "mlkem_bridge.map", base)}', *objects, '-o', elf])
    suffix = '.exe' if os.name == 'nt' else ''
    for fmt, ext in [('binary', 'bin'), ('ihex', 'hex')]:
        run([compiler.parent / ('arm-none-eabi-objcopy' + suffix), '-O', fmt, elf, elf.with_suffix('.' + ext)])
    sizes = run([compiler.parent / ('arm-none-eabi-size' + suffix), elf])
    compiler_version = run([compiler, '--version']).splitlines()[0]
    stack = max_stack(out)
    report = {'board_profile': board, 'compiler': compiler_version, 'cpu_hz': CLOCKS[board, clock],
              'clock_source': 'PLL from HSI' if clock == 'pll' else 'HSI', 'optimization': opt,
              'uart': f'{UART_PINS[uart]}, {baud} 8N1',
              'uart_baud_error_percent': round(error, 3),
              'largest_function_stack_bytes': stack, 'entropy': 'PC os.urandom via UART',
              'arena_capacity': 32768, 'reserved_stack': 16384, 'sizes': sizes.strip(),
              'elf_sha256': hashlib.sha256(elf.read_bytes()).hexdigest(),
              'validation': 'CROSS-COMPILED ONLY; NOT RUN ON STM32'}
    (out / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    ascii_build.copy_back(out, final)
    print(sizes, end='')
    print(f'Cau hinh: {board} {CLOCKS[board, clock] // 1000000} MHz ({clock}), -{opt}, {UART_PINS[uart]}, '
          f'UART {baud} baud (sai so {error:+.2f}%), stack ham lon nhat {stack} byte')
    print(f'Created: {final / elf.name}\nChua nap/chay tren STM32.')


def max_stack(out):
    """Stack lon nhat cua mot ham (tu file .su cua GCC); chua cong theo chuoi goi ham."""
    largest = 0
    for su in out.glob('*.su'):
        for line in su.read_text(encoding='utf-8', errors='replace').splitlines():
            parts = line.split('\t')
            if len(parts) >= 2 and parts[1].isdigit():
                largest = max(largest, int(parts[1]))
    return largest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    # Nhom dung STM32F405: mac dinh build f405; van giu f411 de tham khao.
    parser.add_argument('--board', choices=['f411', 'f405', 'all'], default='f405')
    parser.add_argument('--clock', choices=['pll', 'hsi'], default='pll',
                        help='pll: 84/168 MHz (mac dinh); hsi: 16 MHz, dung khi PLL loi tren board')
    parser.add_argument('--baud', type=int, default=115200, help='Mac dinh 115200; thu 460800 neu adapter ho tro')
    parser.add_argument('--uart', choices=['usart1', 'usart2'], default='usart1',
                        help='usart1: PA9 TX/PA10 RX (mac dinh, theo day noi cua nhom); usart2: PA2/PA3')
    parser.add_argument('--opt', choices=['Os', 'O2', 'O3'], default='O2')
    parser.add_argument('--compiler', help='Duong dan arm-none-eabi-gcc')
    args = parser.parse_args()
    # Console/pipe cp1252 khong in duoc duong dan co dau; thay ky tu loi thay vi dung build.
    sys.stdout.reconfigure(errors='replace')
    gcc = find_compiler(args.compiler)
    for target in (['f411', 'f405'] if args.board == 'all' else [args.board]):
        build(target, gcc, args.clock, args.baud, args.opt, args.uart)
