# Node A hardware verification

## Evidence recorded on 2026-12-02

Board: EBAZ4205, Zynq xc7z010. JTAG: Digilent JTAG-SMT2. UART: CP210x on COM10, 115200 baud, 8N1.

- The reference Encaps executable builds successfully from `gui/nodeA/tools`.
- Host verification: `python -m pytest -p no:cacheprovider gui/nodeA/tests -q -m "not hardware" --tb=short` reported **73 passed, 2 deselected**, before GUI implementation. Windows sandbox temp-directory permissions required execution with normal tool access. The initial permission errors were setup failures, not failed ML-KEM assertions.
- `xsdb vitis_workspace/mlkem_ps/launch_mlkem.tcl --standalone` recovered the stalled CPU through PS reset, programmed the existing bitstream, initialized PS and downloaded the existing ELF. The script reported `MLKEM_DOWNLOAD_OK`.
- `python gui/nodeA/cli.py --port COM10 ping` then returned `Board protocol version 1`.
- `python gui/nodeA/cli.py --port COM10 roundtrip --reference-tool gui/nodeA/tools/build/reference_encaps.exe` exited **1**: the board answered PING but did not answer RESET_SESSION.
- Repeating the volatile download recovered the board, and a final PING again returned version 1. The board was left responsive to PING.
- The new Tkinter application was also exercised against real COM10 while RESET_SESSION timed out. Tk processed 113 heartbeat callbacks during a seven-second probe, surfaced ERROR and closed successfully. The board was recovered by a further volatile download and final PING version 1. This verifies responsiveness on the failing UART path, not successful key establishment.

No normal or modified-ciphertext hardware round trip has passed. The command never reached successful KeyGen/Encaps/Decaps, so neither shared-secret comparison is claimed. GUI tests with a fake board do not remove this hardware limitation.

## Confirmed reset wiring fault

The XSA ZIP archive `vitis_workspace/mlkem_platform/hw/mlkem_keygen_uart.xsa` contains `mlkem_uart.hwh`. Its `/reset` proc_sys_reset instance has `C_AUX_RESET_HIGH=0`. Its `aux_reset_in` port is ACTIVE_LOW and is connected to `zero_dout`. The `/zero` xlconstant instance has `CONST_VAL=0x0`.

The inspected XSA has SHA-256 `54766509BE458E3412499F2F0A492DBCC2EA90AE9C682E2C057E951F56EC4ECA`. The copy in `vitis/mlkem_keygen_uart.xsa` is identical. This evidence applies to those exports, not an independently corrected replacement XSA.

This permanently asserts the auxiliary reset. `/reset/interconnect_aresetn` drives `axi_bus.ARESETN`. `/reset/peripheral_aresetn` drives `keygen.s_axi_aresetn`, `axi_bus.S00_ARESETN` and `axi_bus.M00_ARESETN`. The AXI path and accelerator therefore remain in reset. Firmware's first PL register access can stall CPU0 and prevent a normal debug halt.

## Required hardware repair

The checkout has IP RTL and exported bitstream/XSA files, but no originating Vivado `.xpr`, block design `.bd`, or reproducible design-generation Tcl script. Editing the exported HWH alone cannot repair the programmed FPGA.

In the original Vivado block design:

1. Correct `/reset/aux_reset_in` so its configured active-low input is deasserted, for example drive it with a constant one. Preserve the intended external reset and synchronization wiring.
2. Validate the design and regenerate the bitstream and XSA together.
3. Update the existing Vitis platform from the matching new XSA and rebuild the PS application, ensuring the launch bitstream and initialization files come from that same hardware export.
4. Download, run PING, then run both normal and `--modify-ciphertext` round trips.
5. Configure `NODEA_PORT` and `NODEA_REFERENCE_TOOL`, then run the hardware-marked integration tests. Require both comparisons to pass before marking milestone M3 complete.

The inspected export has a static reset-wiring fault as described above. The original Vivado project or a corrected replacement XSA with its matching bitstream is needed to repair and verify the design. Its location has been requested from the user. No SD, NAND or QSPI contents were modified during verification.

## Task 8 PC-first status (2026-12-02)

The user confirmed that the FPGA was unplugged during this phase. No UART, JTAG, reset, or physical recovery tests were run after that clarification. An earlier adapter-only COM10 PING timed out before the clarification; with the FPGA disconnected that result does not establish firmware liveness or failure. The physical 100-round run, reboot/unplug recovery, and manual peer AES decryption remain pending.

Existing export identity: XSA `vitis_workspace/mlkem_platform/hw/mlkem_keygen_uart.xsa`, SHA-256 `54766509BE458E3412499F2F0A492DBCC2EA90AE9C682E2C057E951F56EC4ECA`; bitstream `vitis_workspace/mlkem_platform/hw/sdt/mlkem_keygen_uart.bit`, SHA-256 `7A5DF23843FA0DEA49530AE55E060244F7EFA0106FEAC7592DC96E08EDC68AE9`. The XSA is the existing export and is not asserted to match any corrected hardware source. No `.xpr`, `.bd`, or Vivado generation Tcl was found in the searched `hw`, `vitis`, and `vitis_workspace` directories.

A bounded existing PS build attempt stalled in the generated `print_build_info` step before compilation. The prior ELF and map were preserved and are not fresh Task 8 build evidence. Firmware protocol v1 does not expose the RTL cycle counter at AXI `+0x08`; software measurements therefore leave PL cycles unavailable and report host elapsed time separately.
