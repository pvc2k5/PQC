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
```

`ping` sends PING only (`connect(reset_session=False)`): RESET_SESSION makes
the firmware soft-reset the PL accelerator over AXI, so a liveness check must
not depend on the PL. `keygen` still performs the full PING + RESET_SESSION
handshake.

`keygen` creates 64 fresh seed bytes with Python's `secrets` module, keeps the
seed out of command output, and writes exactly 1184 public-key bytes to the
requested file. The CLI supports PING and KEYGEN. The reference Encaps plus
DECAPS round trip is part of the next integration step.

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
reset, so the first PL access hangs CPU0 until the next download.
