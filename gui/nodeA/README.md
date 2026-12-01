# Node A PC Client

The host client talks to the existing Node A binary UART protocol over a
115200-baud serial connection. Each connection performs a PING version check
and RESET_SESSION handshake before use.

## Setup

Use the existing `mlkem_project` Conda environment and install
`PQC/gui/nodeA/requirements.txt` if pyserial is not present.

## CLI

Run from `PQC/`:

```powershell
python gui/nodeA/cli.py --port COMx ping
python gui/nodeA/cli.py --port COMx keygen --public-key-out pk.bin
python gui/nodeA/cli.py --port COMx roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe
python gui/nodeA/cli.py --port COMx roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe --modify-ciphertext
```

`ping` sends PING only (`connect(reset_session=False)`): RESET_SESSION makes
the firmware soft-reset the PL accelerator over AXI, so a liveness check must
not depend on the PL. `keygen` still performs the full PING + RESET_SESSION
handshake.

`keygen` creates 64 fresh seed bytes with Python's `secrets` module, keeps the
seed out of command output, and writes exactly 1184 public-key bytes to the
requested file.

`roundtrip` generates a board key pair, runs the reference Encaps tool on the
host with the board public key and 32 fresh message bytes, sends the
ciphertext to the board for DECAPS, and compares the board shared secret with
the reference shared secret. It keeps one connection open for KEYGEN, Encaps,
and DECAPS. `--modify-ciphertext` flips one ciphertext bit before DECAPS and
expects the implicit-rejection key `SHAKE256(z || ciphertext)` truncated to 32
bytes. `--work-dir DIR` keeps `pk.bin`, `m.bin`, `ct.bin`, and
`expected_key.bin` in `DIR`. `--tool-timeout SECONDS` sets the reference tool
deadline, which defaults to 30 seconds. Key bytes are never printed.

## Reference Encaps tool

`gui/nodeA/tools/reference_encaps.c` is a host program built from the
production ML-KEM sources and the fail-closed RNG provider. It needs no RNG
because it calls the internal encapsulation entry point with the message
supplied on the command line. Build it from `PQC/`:

```powershell
cmake -S gui/nodeA/tools -B gui/nodeA/tools/build -G Ninja
cmake --build gui/nodeA/tools/build --config Release
```

Use `-G Ninja` or `-G "MinGW Makefiles"` when Visual Studio is not installed.
Set `-DCMAKE_C_COMPILER=C:/MinGW/mingw32/bin/gcc.exe` if CMake does not find
a compiler. The executable is `gui/nodeA/tools/build/reference_encaps.exe`.
Its usage is `reference_encaps <pk.bin> <m.bin> <ct.bin> <expected_key.bin>`.
It exits with 2 for bad arguments, 3 for file errors, 4 for wrong sizes, and
5 for a library rejection such as an invalid public key.

Hardware tests use the same tool. From `PQC/`:

```powershell
$env:NODEA_PORT="COM10"; $env:NODEA_REFERENCE_TOOL="gui/nodeA/tools/build/reference_encaps.exe"
python -m pytest -p no:cacheprovider gui/nodeA/tests/test_integration.py -m hardware -q
```

Host-only tests run without a board: `python -m pytest -p no:cacheprovider gui/nodeA/tests -q -m "not hardware"`.
The hardware tests skip with a reason when either environment variable is unset.

## Python API

```python
from board_client import BoardClient

client = BoardClient("COMx")
client.connect()
try:
    result = client.keygen(seeds)  # seeds must contain exactly 64 bytes
finally:
    client.close()
```

`BoardClient(port, baudrate=115200, timeout_s=5.0)` uses the port name, UART
speed in bits per second, and one absolute deadline in seconds per request.
`connect()` verifies protocol version 1 and clears any prior board session.
`ping()` returns the firmware protocol version. `keygen(seeds)` returns an
immutable `KeygenResult` with a board-issued session ID and 1184-byte public
key. `decaps(session_id, ciphertext)` accepts the active session and one
1088-byte ciphertext, then returns 32 bytes. `reset_session()` invalidates
the current board session. `close()` closes UART and clears host-side session
state. Invalid input raises `ValueError`; transport and board failures raise
`BoardError` and close the connection when the outcome may be uncertain.

The client accepts an optional keyword-only `transport_factory` for a
serial-like fake in tests. It must provide `read`, `write`, and mutable
`timeout`/`write_timeout` attributes.

## Hardware status

The board UART is the CP210x adapter (COM10 on the development PC; COM5 and
COM6 are Bluetooth links). `ping` has been verified on COM10 after a JTAG
download with `my_tool\flash_mlkem.ps1`. KEYGEN and RESET_SESSION are not
verified: the current bitstream holds the PL AXI interconnect and keygen in
reset, so the first PL access hangs CPU0 until the next download. Because of
the same block, the KEYGEN-based round trip is unverified on the board. Its
host-side logic and the reference tool are covered by host tests only.
