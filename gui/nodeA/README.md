# Node A PC Client

The host client talks to the existing Node A binary UART protocol over a
115200-baud serial connection. Each connection performs a PING version check
and RESET_SESSION handshake before use.

## Setup

From `PQC/`, use the `mlkem_project` Conda environment and install runtime and test dependencies:

```powershell
conda activate mlkem_project
python -m pip install -r gui/nodeA/requirements.txt
python -m pip install pytest
```

The host test harness and reference Encaps executable require a C compiler. Build the tool with CMake and Ninja as shown below. Run host tests with:

```powershell
python -m pytest -p no:cacheprovider gui/nodeA/tests -m "not hardware" -q
```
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

## Hardware identity and current verification status

The UART adapter is a CP210x. COM10 was the adapter port in earlier development notes; COM5 and COM6 are Bluetooth links. The user confirmed the FPGA is unplugged for the current Task 8 PC-first work. An earlier adapter-only COM10 PING timed out before clarification; with the FPGA disconnected this does not establish firmware liveness or failure. No serial, JTAG, reset, or hardware recovery action was performed after clarification.

The available Vitis platform export is `vitis_workspace/mlkem_platform/hw/mlkem_keygen_uart.xsa` (SHA-256 `54766509BE458E3412499F2F0A492DBCC2EA90AE9C682E2C057E951F56EC4ECA`). Its bitstream is `vitis_workspace/mlkem_platform/hw/sdt/mlkem_keygen_uart.bit` (SHA-256 `7A5DF23843FA0DEA49530AE55E060244F7EFA0106FEAC7592DC96E08EDC68AE9`). These identify the existing export; they do not establish that it matches a corrected design. Vitis 2026.1 is installed. The final PS build is unverified: the bounded generated CMake/Ninja build stalled in `print_build_info` before compilation. Existing ELF/map files were left unchanged. No Vivado project, block design, or generation Tcl was found in the searched `hw`, `vitis`, and `vitis_workspace` trees.

The current firmware protocol v1 does not return the RTL cycle counter at CSR offset `+0x08`. The repeated-roundtrip CLI therefore reports host duration per complete KEYGEN/Encaps/DECAPS attempt, and reports PL keygen cycles as unavailable with a reason; host elapsed time is never presented as a PL cycle measurement. The 100-round hardware run and manual peer workflow remain pending a connected, matching board.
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

## Repeated roundtrip and recovery

Build the reference tool as above, connect a verified board, then run from `PQC/`:

```powershell
python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe --rounds 100
```

Each completed round prints its session ID, shared-secret match result, host roundtrip seconds, and `pl_keygen_cycles=unavailable`; the summary reports requested/completed rounds and mismatch count. A mismatch returns a failing exit status. A board or reference-tool failure stops the run without resending KEYGEN, and the error reports how many prior rounds completed. Do not pass `--work-dir` unless retaining its generated keys is intended: it contains `expected_key.bin` (a shared secret) as well as the ciphertext and public input.

After a missing reference Encaps response, the GUI remains waiting for peer ciphertext; it cannot manufacture a valid ciphertext. Wait for the peer tool or cancel/disconnect the workflow, then restart with a fresh key pair. If a serial request times out or the connection becomes uncertain, do not retry KEYGEN on that connection. Disconnect/reconnect (or restart the application); connect performs PING and RESET_SESSION and clears host session state. A new successful KEYGEN invalidates the previous firmware session. Reset and reconnect require a functioning board. For corrupted UART input, bad lengths, or tool errors, treat the current attempt as failed and begin a fresh session after the transport is usable. These software paths have host regression coverage; reboot/unplug and 100-round physical recovery have not been exercised in this run.

The GUI's **Export AES packet** action writes the completed version 1 GCM packet JSON off the Tk thread. Share that JSON with the peer only after the UI reports export completion. The peer decrypts with the matching Decaps shared secret and session ID as four-byte little-endian associated data; the PC application does not export that key.

## Peer handoff and reference decryption

For a connected matching board, start the GUI from `PQC/`, export its public key, and give that `pk.bin` plus a 32-byte `m.bin` to the peer running Encaps. The peer returns `ct.bin`; the GUI imports those exact 1088 bytes for the same session. After Decaps completes, choose **Export AES packet** and send the resulting JSON packet to the peer. The reference tool writes `expected_key.bin`, the Encaps shared key, alongside `ct.bin`:

```powershell
python -c "from pathlib import Path; from secrets import token_bytes; Path('m.bin').write_bytes(token_bytes(32))"
& gui/nodeA/tools/build/reference_encaps.exe pk.bin m.bin ct.bin expected_key.bin
```

On the peer, from `PQC/`, decrypt the packet with the key file (the snippet prints the recovered application message, never the key):

```powershell
python -c "import sys; sys.path.insert(0, 'gui/nodeA'); from aes_service import GcmPacket, decrypt_message; p=GcmPacket.from_json(open('packet.json', encoding='utf-8').read()); print(decrypt_message(open('expected_key.bin','rb').read(), p))"
```

The peer validates the GCM tag using the session ID embedded in the packet as little-endian associated data. This is the documented future connected-board procedure; this manual exchange has not been executed in the current PC-first run.
