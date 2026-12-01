# Called by Vitis before attaching to CPU0. This board boots software from SD;
# stop both cores before replacing PL or reinitializing clocks and DDR.
# All downloads are volatile. This script does not program SD/NAND/flash.
set mlkem_component_dir [file dirname [file normalize [info script]]]

connect -url tcp:127.0.0.1:3121

set detected_targets {}
for {set attempt 0} {$attempt < 40} {incr attempt} {
    set detected_targets [targets -target-properties]
    if {[llength $detected_targets] > 0} {
        break
    }
    after 250
}

puts "=== JTAG visible to launch script ==="
jtag targets

puts "=== CPUs visible to launch script ==="
targets

if {[llength $detected_targets] == 0} {
    error "No targets visible after waiting 10 seconds"
}
foreach core {0 1} {
    targets -set -filter "name =~ \"*Cortex-A9*#$core\""
    if {[catch {stop} result] && ![string match -nocase "*already stopped*" $result]} {
        error "Cannot halt CPU${core} before initialization: $result"
    }
}

targets -set -filter {name == "xc7z010"}
fpga -file [file join $mlkem_component_dir _ide bitstream mlkem_keygen_uart.bit]

targets -set -filter {name =~ "APU*"}
source [file join $mlkem_component_dir _ide psinit ps7_init.tcl]
ps7_init
ps7_post_config

targets -set -filter {name =~ "*Cortex-A9*#0"}
rst -processor
dow [file join $mlkem_component_dir build mlkem_ps.elf]
con
puts "ML-KEM PS: ELF downloaded and CPU0 resumed; CPU1 remains halted."
