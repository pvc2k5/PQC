"""Build firmware Node B cho STM32F405 (168 MHz, USART1 PA9/PA10, 115200).

    python build.py [--compiler DUONG_DAN_GCC] [--opt O2]
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SRC = HERE / 'src'
NODE_A = REPO / 'vitis_workspace/mlkem_ps/src'
NODE_B = REPO / 'vitis_workspace/mlkem_ps_nodeB/src'
# Phần dùng chung với bản Zynq, không sao chép.
SHARED = [NODE_B / 'encaps_handler.c', NODE_A / 'app/protocol.c', NODE_A / 'app/firmware_loop.c']
PORTABLE = [*SHARED, SRC / 'kem_adapter.c', SRC / 'arena.c', SRC / 'kem_backend.c']
INCLUDES = [SRC / 'compat', SRC, NODE_A / 'app', NODE_A, NODE_B, REPO / 'sw/mlkem/include']
WARNINGS = ['-std=gnu11', '-Wall', '-Wextra', '-Werror']
VITIS_GCC = r'F:\Xilinx\Vitis\2022.2\gnu\aarch32\nt\gcc-arm-none-eabi\bin\arm-none-eabi-gcc.exe'


def include_flags():
    return [part for path in INCLUDES for part in ('-I', str(path))]


def find_compiler(explicit):
    for candidate in (explicit, os.environ.get('ARM_GCC'), shutil.which('arm-none-eabi-gcc'), VITIS_GCC):
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    raise SystemExit('Không tìm thấy arm-none-eabi-gcc, hãy truyền --compiler')


def run(args):
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)
    return result.stdout


def build(gcc, opt):
    if not str(REPO).isascii():
        raise SystemExit('GCC trên Windows cần đường dẫn không dấu')
    out = HERE / 'build'
    out.mkdir(exist_ok=True)
    flags = [*WARNINGS, f'-{opt}', '-mcpu=cortex-m4', '-mthumb', '-mfloat-abi=soft', '-ffunction-sections',
             '-fdata-sections', '-fstack-usage', '-fno-common', '-DBRIDGE_F405', *include_flags()]
    objects = []
    for source in [*PORTABLE, SRC / 'main.c', SRC / 'startup.c']:
        objects.append(out / (source.stem + '.o'))
        run([gcc, *flags, '-c', source, '-o', objects[-1]])
    elf = out / 'stm32_nodeB.elf'
    run([gcc, *flags, '-nostartfiles', '--specs=nosys.specs', '-T', HERE / 'stm32.ld', '-Wl,--gc-sections',
         f'-Wl,-Map={out / "stm32_nodeB.map"}', *objects, '-o', elf])

    def tool(name):
        return gcc.parent / (f'arm-none-eabi-{name}' + gcc.suffix)
    run([tool('objcopy'), '-O', 'ihex', elf, elf.with_suffix('.hex')])
    run([tool('objcopy'), '-O', 'binary', elf, elf.with_suffix('.bin')])
    print(run([tool('size'), elf]), end='')
    print('Created:', elf.with_suffix('.hex'))


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--opt', choices=['Os', 'O2', 'O3'], default='O2')
    parser.add_argument('--compiler')
    args = parser.parse_args()
    build(find_compiler(args.compiler), args.opt)
