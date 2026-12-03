"""Build firmware Node B cho Cortex-A9 bằng Vitis 2022.2 (xsct + arm-none-eabi-gcc).

    python build.py [--vitis F:\\Xilinx\\Vitis\\2022.2] [--opt O2]
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NODE_A = ROOT / 'vitis_workspace/mlkem_ps/src'
MLKEM = ROOT / 'sw/mlkem'
VENDOR = MLKEM / 'third_party/mlkem-native/mlkem'
LIBRARY = [MLKEM / 'src/kem.c', MLKEM / 'src/kpke.c', NODE_A / 'app/rng_disabled.c'] + [
    VENDOR / 'src' / name for name in (
        'compress.c', 'debug.c', 'poly.c', 'poly_k.c', 'sampling.c', 'verify.c',
        'fips202/fips202.c', 'fips202/fips202x4.c', 'fips202/keccakf1600.c')]
CORE = [HERE / 'src/encaps_handler.c', NODE_A / 'app/protocol.c', NODE_A / 'app/firmware_loop.c']
INCLUDES = [HERE / 'src', NODE_A / 'app', NODE_A, MLKEM / 'include', VENDOR, VENDOR / 'src']
DEFINES = ['-DMLK_CONFIG_PARAMETER_SET=768', '-DMLK_CONFIG_NAMESPACE_PREFIX=mlkem768_backend']
CPU = ['-mcpu=cortex-a9', '-mfpu=vfpv3', '-mfloat-abi=hard']


def run(*args, **kw):
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, **kw)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)
    return result.stdout


def find_vitis(value):
    for path in (value, os.environ.get('XILINX_VITIS'), r'F:\Xilinx\Vitis\2022.2', r'C:\Xilinx\Vitis\2022.2'):
        if path and Path(path).is_dir():
            return Path(path)
    raise SystemExit('Vitis 2022.2 not found; pass --vitis')


def make_bsp(vitis, out):
    workspace = out / 'ws'
    bsp = workspace / 'nodeB_platform/ps7_cortexa9_0/standalone_domain/bsp/ps7_cortexa9_0'
    if not (bsp / 'lib/libxil.a').is_file():
        xsct = vitis / 'bin' / ('xsct.bat' if os.name == 'nt' else 'xsct')
        run(xsct, HERE / 'create_bsp.tcl', (ROOT / 'vitis/mlkem_keygen_uart.xsa').as_posix(),
            workspace.as_posix(), cwd=out)
    return bsp


def main():
    sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vitis')
    parser.add_argument('--opt', default='O2', choices=['Os', 'O2', 'O3'])
    args = parser.parse_args()
    out = HERE / 'build'
    out.mkdir(exist_ok=True)
    vitis = find_vitis(args.vitis)
    bsp = make_bsp(vitis, out)
    tools = next((vitis / 'gnu/aarch32').glob('*/gcc-arm-none-eabi/bin'))
    exe = '.exe' if os.name == 'nt' else ''
    gcc = tools / ('arm-none-eabi-gcc' + exe)
    flags = [f'-{args.opt}', '-g', '-std=gnu11', '-Wall', '-Wextra', '-ffunction-sections',
             '-fdata-sections', '-fstack-usage', *CPU, *DEFINES]
    for path in [*INCLUDES, HERE / 'src/compat', bsp / 'include']:
        flags += ['-I', path]
    objects = []
    for source in [HERE / 'src/main.c', *CORE, NODE_A / 'drivers/uart_transport.c', *LIBRARY]:
        objects.append(out / (source.stem + '.o'))
        run(gcc, *flags, '-c', source, '-o', objects[-1])
    elf = out / 'mlkem_ps_nodeB.elf'
    # ML-KEM để các đa thức trên stack nên dành sẵn 64 KiB.
    # Cùng file khởi động như Xilinx.spec: BSP lo mã reset thay cho crt0.
    spec = out / 'Xilinx.spec'
    spec.write_text('*startfile:' + chr(10) + 'crti%O%s crtbegin%O%s' + chr(10), encoding='ascii')
    run(gcc, *CPU, f'-specs={spec}', '-T', NODE_A / 'lscript.ld', '-Wl,--defsym,_STACK_SIZE=0x10000',
        '-Wl,--gc-sections', f'-Wl,-Map={out / "mlkem_ps_nodeB.map"}', *objects, f'-L{bsp / "lib"}',
        '-Wl,--start-group', '-lxil', '-lgcc', '-lc', '-Wl,--end-group', '-o', elf)
    print(run(tools / ('arm-none-eabi-size' + exe), elf), end='')
    print('Created', elf)


if __name__ == '__main__':
    main()
