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

## Tkinter application

Launch the desktop workflow from `PQC/` with:

```powershell
python gui/nodeA/main.py
```

Choose the serial port and baud rate, connect, enter the message, then select
**Start KeyGen**. Export the generated 1184-byte public key for the peer's
Encaps operation. Import the peer's raw 1088-byte ciphertext file to run
Decaps for the session that produced that public key. The window keeps serial
work off the Tk thread and remains responsive while the board responds.

After a complete, successful Decaps response for the active session, the PC
encrypts the captured message with AES-256-GCM using the 32-byte Decaps shared
secret. The 12-byte nonce is freshly generated for each packet. The packet
stores the 16-byte tag separately and binds the little-endian 4-byte session ID
as associated data. `COMPLETE` means local encryption finished. It does not
mean a peer received the packet or verified its tag. The UI does not display
or save key seeds or the Decaps shared secret. Closing the window cancels UI
polling and returns immediately while transport cleanup continues in the
background.

The `aes_service` module exposes immutable `GcmPacket` values,
`encrypt_message(key, message, session_id)`, and
`decrypt_message(key, packet)`. JSON version 1 uses integer `version` and
`session_id` fields plus lowercase hex strings for `nonce`, `ciphertext`, and
`tag`. A peer must use the same associated data and validate the tag before
using plaintext. `GcmPacket.to_json()` and `GcmPacket.from_json()` provide the
version 1 serialization boundary.

The Python controller API is available from `gui/nodeA/controller.py`:

```python
from controller import NodeAController, WorkflowState

controller = NodeAController()


def handle_ui_event(event):
    if event.kind == "state" and event.payload.state is WorkflowState.READY:
        controller.start("message snapshot")
    elif event.kind == "keygen_complete":
        session_id = event.payload.session_id
        # After peer Encaps completes, submit its matching ciphertext bytes.
        controller.submit_ciphertext(session_id, ciphertext_bytes)


controller.connect("COM10", 115200)
# Poll controller.poll_events() on the UI thread and pass each event to the handler.
```

`connect` queues the serial handshake and returns immediately. The caller must
wait for a `state` event carrying `WorkflowState.READY` before calling `start`.
`start` snapshots the message and publishes `keygen_complete` with the session
ID and public key. Import code must associate ciphertext with that session ID.
`submit_ciphertext` queues Decaps. `poll_events()` returns immutable events for
the current generation and discards queued events from cancelled generations.

The controller uses AES-256-GCM by default. An optional encryptor callback can
replace it for integrations and accepts `(shared_key, message, session_id)`;
it must return an immutable packet. If cancellation happens before encryption
admission, it is not invoked. Once admitted, it may finish after disconnect or
shutdown, without blocking the UI. The controller discards its result if the
workflow was cancelled while it ran.

The GUI reads no more than 1089 bytes from an imported ciphertext file, and
file reads run off the Tk thread. It captures the session ID and local
workflow generation before reading, then discards results if either changed.

A successful host workflow does not establish that the physical PL design is
operational. The documented board limitation above still applies.
