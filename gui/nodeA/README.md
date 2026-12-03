# Node A ML-KEM Client

Node A is the PC application for controlling the Node A FPGA board and preparing encrypted messages for a peer. It uses ML-KEM-768 to establish a 32-byte shared secret, then uses that secret as an AES-256-GCM key to protect the application message.

The application provides a command-line interface for board diagnostics and key-establishment checks, a Tkinter desktop interface for the message workflow, and Python modules for integration. The PC communicates with the board through the version 1 binary UART protocol at 115200 baud by default.

## How Node A Works

| Operation      | Runs on                                      | Purpose                                                                   |
| -------------- | -------------------------------------------- | ------------------------------------------------------------------------- |
| KeyGen         | Board PL accelerator, managed by PS firmware | Generate a key pair and return the public key with a session ID           |
| Encaps         | Peer or host reference tool                  | Use the public key to produce a KEM ciphertext and a shared secret        |
| Decaps         | Board PS firmware                            | Use the active secret key and KEM ciphertext to recover the shared secret |
| AES encryption | Node A PC                                    | Encrypt the application message with the Decaps shared secret             |
| AES decryption | Peer                                         | Authenticate and decrypt the packet with the Encaps shared secret         |

The board retains the ML-KEM secret key. The UART API returns the public key after KeyGen and the shared secret after Decaps. The GUI does not display or export seeds or shared secrets.

```text
Node A PC + board                            Peer or reference tool
       |                                              |
       |--- public key from board KeyGen ------------>|
       |                                              | Encaps
       |<-- ML-KEM ciphertext -------------------------|
       |                                              |
       | Board Decaps recovers shared secret          | Holds matching secret
       | PC encrypts message with AES-256-GCM          |
       |                                              |
       |--- exported AES packet JSON ---------------->|
       |                                              | Verify tag and decrypt
```

The current GUI exchanges files manually. Exporting a packet prepares it for transfer. The application does not automatically send it to a remote peer or receive a delivery acknowledgement.

### Data Sizes

| Item                       |       Size | Notes                                                                          |
| -------------------------- | ---------: | ------------------------------------------------------------------------------ |
| KeyGen input seeds         |   64 bytes | Fresh 32-byte seed `d` followed by fresh 32-byte seed `z`, generated on the PC |
| ML-KEM public key `pk.bin` | 1184 bytes | Exported for Encaps                                                            |
| ML-KEM secret key          | 2400 bytes | Retained on the board                                                          |
| Encaps input `m.bin`       |   32 bytes | Random Encaps input, separate from the application message                     |
| KEM ciphertext `ct.bin`    | 1088 bytes | Imported for board Decaps                                                      |
| Shared secret              |   32 bytes | Must match between Encaps and Decaps                                           |
| AES-GCM nonce              |   12 bytes | Freshly generated for each encryption                                          |
| AES-GCM tag                |   16 bytes | Verified by the peer before accepting plaintext                                |

`ct.bin` is the ML-KEM ciphertext used for key establishment. The `ciphertext` field in the AES packet contains the encrypted application message. These are separate objects.

## Setup

All commands below use PowerShell and run from the `PQC/` directory. If your terminal starts at the repository's parent directory, enter `cd PQC` first. Replace `COM10` with the board's actual serial port.

### 1. Prepare the Hardware

1. Connect and power the board.
2. Connect its UART interface to the PC and install the adapter driver if needed.
3. Program a matching bitstream and run the matching PS firmware using the project's Vitis workflow.
4. Close other serial terminals before connecting from the CLI or GUI.

The reference Encaps tool runs on the host. KeyGen and Decaps require a connected board with a working PL accelerator and PS firmware. See [Hardware verification notes](docs/hardware-verification.md) for the recorded board limitations and repair procedure.

### 2. Prepare the Python Environment

Reuse the `mlkem_project` Conda environment if it already exists. Create it only when absent.

```powershell
conda env list
```

For a new environment, run:

```powershell
conda create -n mlkem_project python=3.12 tk -y
```

Activate the environment and install the dependencies:

```powershell
conda activate mlkem_project
python -m pip install -r gui/nodeA/requirements.txt
```

The requirements include `pyserial` for UART access, `cryptography` for AES-GCM, and `pytest` for verification. The desktop application also requires Tkinter, provided by the Conda `tk` package.

List the available serial ports:

```powershell
python -m serial.tools.list_ports
```

The documented development adapter is a CP210x. Its COM number can change between PCs or USB connections.

### 3. Build the Reference Encaps Tool

Install a C99 compiler, CMake 3.16 or later, and Ninja, then build:

```powershell
cmake -S gui/nodeA/tools -B gui/nodeA/tools/build -G Ninja
cmake --build gui/nodeA/tools/build --config Release
```

The Ninja build produces `gui/nodeA/tools/build/reference_encaps.exe` on Windows. If CMake cannot find your compiler, provide its actual path during configuration. For example, for a GCC installation at the following location:

```powershell
cmake -S gui/nodeA/tools -B gui/nodeA/tools/build -G Ninja -DCMAKE_C_COMPILER=C:/MinGW/mingw32/bin/gcc.exe
```

Use a fresh build directory when changing the generator or compiler. `MinGW Makefiles` is another option when MinGW Make is installed.

The tool builds against this repository's ML-KEM implementation. It calls the deterministic internal Encaps entry point with the supplied 32-byte `m.bin`, so it does not request randomness from the disabled firmware RNG provider.

## Command-Line Interface

Global options must appear before the subcommand.

```text
python gui/nodeA/cli.py --port PORT [--baudrate RATE] [--timeout SECONDS] COMMAND
```

| Option       | Default  | Meaning                                            |
| ------------ | -------- | -------------------------------------------------- |
| `--port`     | Required | UART device, such as `COM10`                       |
| `--baudrate` | `115200` | UART speed in bits per second                      |
| `--timeout`  | `5.0`    | Absolute deadline in seconds for each UART request |

Display general or command-specific help:

```powershell
python gui/nodeA/cli.py --help
python gui/nodeA/cli.py --port COM10 roundtrip --help
```

### Check Firmware Communication

```powershell
python gui/nodeA/cli.py --port COM10 ping
```

Expected output:

```text
Board protocol version 1
```

`ping` checks UART and firmware communication without `RESET_SESSION`. A successful PING does not verify the accelerator. The other CLI commands connect with PING followed by `RESET_SESSION`, which also resets the PL accelerator through AXI.

### Generate and Export a Public Key

```powershell
python gui/nodeA/cli.py --port COM10 keygen --public-key-out pk.bin
Get-Item -LiteralPath pk.bin | Select-Object Name, Length
```

Success prints `KeyGen succeeded for session ...` and reports 1184 public-key bytes written. The file length must be exactly 1184 bytes. The command creates 64 fresh seed bytes with Python's `secrets` module and does not print them.

This command is a standalone KeyGen check. The CLI has no standalone `encaps`, `decaps`, or AES packet subcommand. Use `roundtrip` for a complete key-establishment check, or use the GUI for the manual peer workflow. A new `keygen` or `roundtrip` invocation connects with `RESET_SESSION` and invalidates the prior session.

### Check KeyGen, Encaps, and Decaps Together

```powershell
python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe
```

The command keeps one UART connection open while it:

1. Generates fresh KeyGen seeds and requests a board key pair.
2. Passes the returned public key and a fresh 32-byte Encaps input to the reference tool.
3. Reads the tool's 1088-byte KEM ciphertext and 32-byte shared secret.
4. Sends that ciphertext to board Decaps with the same session ID.
5. Compares the board shared secret with the reference shared secret without printing key bytes.

Success requires `MATCH`, `Completed rounds: 1/1`, and `mismatches=0`. Check the process status immediately after the command with `$LASTEXITCODE`. Zero means success. A board, file, tool, or comparison failure returns 1. Argument parsing errors return 2.

To retain diagnostic files:

```powershell
python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe --work-dir nodea-check
Get-ChildItem -LiteralPath nodea-check/round-0001 | Select-Object Name, Length
```

Each round gets its own directory, such as `nodea-check/round-0001`, containing `pk.bin`, `m.bin`, `ct.bin`, and `expected_key.bin`. Without `--work-dir`, the tool files use a temporary directory. `expected_key.bin` contains the shared secret, and `m.bin` is sensitive Encaps input. Keep diagnostic files private and remove them when no longer needed.

### Check Modified-Ciphertext Handling

```powershell
python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe --modify-ciphertext
```

This check flips one bit in the KEM ciphertext before Decaps. It expects the board to return the 32-byte implicit-rejection key `SHAKE256(z || modified_ciphertext)`, rather than the original Encaps shared secret. Here `||` means byte concatenation.

`MATCH` means the returned key matches the expected rejection key and differs from the original shared secret. A validly framed request with a modified KEM ciphertext does not produce a ciphertext-validity error. With `--work-dir`, the saved `ct.bin` and `expected_key.bin` remain the original reference outputs. The modified ciphertext and rejection key are computed in memory.

### Run Repeated Checks

```powershell
python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe --rounds 100
```

| Roundtrip option      | Default             | Meaning                                                         |
| --------------------- | ------------------- | --------------------------------------------------------------- |
| `--reference-tool`    | Required            | Path to the reference Encaps executable                         |
| `--rounds`            | `1`                 | Positive number of complete KeyGen, Encaps, and Decaps attempts |
| `--modify-ciphertext` | Off                 | Verify implicit rejection in each round                         |
| `--work-dir`          | Temporary directory | Retain files under `round-0001`, `round-0002`, and so on        |
| `--tool-timeout`      | `30.0`              | Deadline in seconds for each reference-tool invocation          |

The CLI prints the collected per-round results and a summary after the run finishes or stops. A board or tool failure stops the run without automatically resending KeyGen. A comparison mismatch produces a failing final status.

`host_roundtrip_seconds` measures the complete host attempt, including UART and reference-tool work. `pl_keygen_cycles=unavailable` is expected because protocol version 1 does not expose the PL cycle counter at AXI offset `+0x08`.

## Verify One Encrypted Message from Start to Finish

Use this procedure to check an application message, including peer-side AES authentication. The peer can be another machine or a separate terminal on the same PC for a local demonstration. Both Python terminals need the dependencies and access to the Node A modules. The peer also needs the built reference tool.

Keep the GUI connected throughout KeyGen, Encaps, and Decaps. Do not run another board CLI command during this workflow.

### 1. Connect and Generate the Board Key Pair

Start the desktop application:

```powershell
python gui/nodeA/main.py
```

Select the UART port and baud rate, click **Connect**, and wait for `READY`. Enter a test message such as `Hello from Node A`, then click **Start KeyGen**.

Check that the event log reports `KeyGen completed for session ...` and the workflow reaches `WAITING_FOR_CIPHERTEXT`. Record the session ID, then click **Export public key** and save it as `pk.bin`.

Verify the exported file:

```powershell
Get-Item -LiteralPath pk.bin | Select-Object Name, Length
```

A nonzero session ID and an 1184-byte public key confirm that the host accepted the KeyGen response. The later shared-secret and AES checks verify that the exported public key works with the board's retained secret key.

### 2. Run Encaps on the Peer

Transfer `pk.bin` to the peer. In the peer's `PQC/` directory, generate a fresh 32-byte Encaps input:

```powershell
@"
from pathlib import Path
from secrets import token_bytes

Path("m.bin").write_bytes(token_bytes(32))
"@ | python -
```

Run Encaps and check its exit status immediately:

```powershell
& ./gui/nodeA/tools/build/reference_encaps.exe pk.bin m.bin ct.bin expected_key.bin
$LASTEXITCODE
```

A zero exit status indicates success. Verify the file lengths:

```powershell
Get-Item -LiteralPath pk.bin,m.bin,ct.bin,expected_key.bin | Select-Object Name, Length
```

Expected lengths are 1184, 32, 1088, and 32 bytes respectively. File sizes are a structural check. Successful peer decryption in step 5 provides the check that the derived keys agree.

Return only `ct.bin` to Node A. Keep `expected_key.bin` on the peer for decryption. The peer does not need to send its shared secret to Node A.

### 3. Run Decaps on Node A

In the same GUI workflow, click **Import ciphertext** and select the returned `ct.bin`. It must be a raw 1088-byte binary file produced from the public key exported in step 1.

The controller sends the active session ID and KEM ciphertext to the board. After a successful 32-byte Decaps response, the PC encrypts the captured message and reaches `COMPLETE`.

`COMPLETE` confirms that local Decaps and AES encryption finished. It does not confirm that the peer received or authenticated the packet. For a direct byte-for-byte Encaps and Decaps key comparison, use the CLI `roundtrip` check described above.

### 4. Export and Transfer the AES Packet

Click **Export AES packet**, save the result as `packet.json`, and wait for `AES packet exported` before transferring it to the peer.

The version 1 JSON contains exactly these fields:

| Field        | Representation            | Meaning                                  |
| ------------ | ------------------------- | ---------------------------------------- |
| `version`    | Integer `1`               | Packet format version                    |
| `session_id` | Nonzero uint32 integer    | Session that produced the encryption key |
| `nonce`      | Hex string, 24 characters | 12-byte AES-GCM nonce                    |
| `ciphertext` | Hex string                | Encrypted UTF-8 application message      |
| `tag`        | Hex string, 32 characters | 16-byte authentication tag               |

The serializer writes lowercase hex. AES-GCM binds the session ID as four little-endian bytes of associated data. The receiving side must use that same encoding.

### 5. Authenticate and Decrypt on the Peer

Place `packet.json` beside the peer's matching `expected_key.bin`. From `PQC/`, run:

```powershell
@"
import sys
from pathlib import Path

sys.path.insert(0, "gui/nodeA")
from aes_service import GcmPacket, decrypt_message

packet = GcmPacket.from_json(Path("packet.json").read_text(encoding="utf-8"))
key = Path("expected_key.bin").read_bytes()
plaintext = decrypt_message(key, packet)
assert plaintext == "Hello from Node A", "Recovered message differs from the input"
print(f"Verified message for session {packet.session_id}: {plaintext}")
"@ | python -
```

If you entered a different message, update the assertion to match it exactly. This example prints the recovered message and session ID, without printing the shared secret.

The exchange passes when the peer authenticates the GCM tag and recovers the exact original text. A wrong key or a change to the nonce, ciphertext, tag, or session ID causes `InvalidTag`. Treat that packet as failed and do not accept its plaintext.

### Verification Checklist

| Stage            | Required evidence                                                                  |
| ---------------- | ---------------------------------------------------------------------------------- |
| UART             | PING returns protocol version 1                                                    |
| KeyGen           | Successful response, nonzero session ID, and 1184-byte public key                  |
| Encaps           | Tool exits with 0 and produces a 1088-byte ciphertext plus a 32-byte shared secret |
| Decaps           | Active session accepts the matching KEM ciphertext and returns 32 bytes            |
| Key agreement    | CLI reports `MATCH`, or peer AES authentication succeeds using the Encaps key      |
| Local encryption | GUI reaches `COMPLETE` and confirms packet export                                  |
| Message exchange | Peer authenticates the tag and recovers the exact original message                 |

## Automated Verification

Run host tests without accessing a physical board:

```powershell
python -m pytest -p no:cacheprovider gui/nodeA/tests -m "not hardware" -q
```

The C harnesses and reference-tool tests require a C99 compiler. If `gui/nodeA/tests` is absent from your checkout, obtain the local test suite before using these commands. The test directory is locally ignored by `gui/.gitignore`.

For hardware integration tests, connect a matching board, close the GUI, and configure the port and reference tool in the same PowerShell session:

```powershell
$env:NODEA_PORT = "COM10"
$env:NODEA_REFERENCE_TOOL = "gui/nodeA/tools/build/reference_encaps.exe"
python -m pytest -p no:cacheprovider gui/nodeA/tests/test_integration.py -m hardware -q
```

The hardware tests skip when either environment variable is unset. A skipped test does not verify the board. Host tests and reference-tool builds also do not establish physical PL correctness.

## Troubleshooting

| Symptom                                     | What to check or do                                                                                         |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Serial port cannot be opened                | Confirm the port name, adapter driver, board power, and that no other process owns the port                 |
| PING times out                              | Check UART wiring, baud rate, board power, and that the expected PS firmware is running                     |
| PING succeeds but `RESET_SESSION` times out | Check the matching bitstream, AXI connectivity, and PL reset wiring using the hardware verification notes   |
| `BAD_LENGTH`                                | Check raw binary sizes and avoid passing hex text in place of binary files                                  |
| `NO_SESSION` or `STALE_SESSION`             | Start a fresh connected workflow and use ciphertext created from its exported public key                    |
| `HW_ERROR`, `TIMEOUT`, or `INVALID_SK`      | Treat the attempt as failed and inspect the matching firmware and accelerator before restarting             |
| Reference tool is missing or times out      | Check the executable path, build result, inputs, and `--tool-timeout`                                       |
| GUI remains at `WAITING_FOR_CIPHERTEXT`     | Complete peer Encaps and import its output, or cancel by disconnecting and start a fresh workflow           |
| CLI reports `MISMATCH`                      | Confirm the normal or modified-ciphertext mode, then investigate the board KeyGen and Decaps implementation |
| Peer raises `InvalidTag`                    | Check that the packet and peer key belong to the same exchange and that the packet fields were preserved    |

After a UART timeout or uncertain response, the client closes the connection and clears its session state. Reconnect before starting a new attempt. Reconnection performs PING and `RESET_SESSION`, so the board must be responsive. Do not retry KeyGen on an uncertain connection or reuse ciphertext after a new KeyGen, reset, or reconnect.

### Recorded Hardware Status

The [hardware verification record](docs/hardware-verification.md) dated 2026-12-02 documents a board that answered PING but stalled at `RESET_SESSION`. The inspected XSA had an active-low auxiliary reset tied low, holding the AXI path and accelerator in reset. That record contains no successful normal or modified-ciphertext board round trip. The later phase ran with the FPGA disconnected, leaving the 100-round run and manual peer exchange pending.

Those findings apply to the exports identified in that record. Validate a corrected matching bitstream, XSA, and firmware before treating the procedures above as demonstrated board results. Protocol version 1 also leaves PL cycle measurements unavailable.

## Source Map and Integration

| File                       | Responsibility                                                                 |
| -------------------------- | ------------------------------------------------------------------------------ |
| `main.py`                  | Desktop application entry point                                                |
| `gui.py`                   | Tkinter interface, public-key export, ciphertext import, and packet export     |
| `controller.py`            | Background workflow and session-aware UI events                                |
| `cli.py`                   | PING, public-key generation, and roundtrip commands                            |
| `board_client.py`          | Synchronous UART client and active-session validation                          |
| `protocol.py`              | Binary frame encoding, CRC validation, and incremental decoding                |
| `roundtrip.py`             | Reference Encaps invocation, shared-secret comparison, and repeat measurements |
| `aes_service.py`           | AES-256-GCM encryption, authentication, and packet JSON                        |
| `tools/reference_encaps.c` | Host reference Encaps program                                                  |

For Python integration, add `gui/nodeA` to the module search path. `BoardClient(port, baudrate=115200, timeout_s=5.0)` exposes `connect()`, `keygen(seeds)`, `decaps(session_id, ciphertext)`, `reset_session()`, and `close()`. Keep the same client connected between KeyGen and Decaps, and always close it when finished. Invalid inputs raise `ValueError`. Board or transport failures raise `BoardError`.

`NodeAController` provides asynchronous GUI integration. Wait for `WorkflowState.READY` before `start(message)`, handle `keygen_complete`, and submit peer ciphertext with its session ID. Poll `poll_events()` on the UI thread. The controller uses background work for serial operations and discards cancelled workflow results.

For packet integrations, use `GcmPacket.to_json()`, `GcmPacket.from_json()`, `encrypt_message(key, message, session_id)`, and `decrypt_message(key, packet)`. See [UART protocol](docs/uart_protocol.md) for exact frame layouts, command payloads, status codes, and CRC behavior.
