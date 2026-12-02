# Load Node B into DDR over JTAG (volatile, nothing is written to SD/NAND):
#     xsdb run_nodeB.tcl --standalone
# Reuses the Node A launcher, which safely stops the PYNQ Linux the board boots
# from SD, and only replaces the ELF path. Start hw_server first.
set here [file dirname [file normalize [info script]]]
set launcher [file normalize [file join $here .. mlkem_ps launch_mlkem.tcl]]
set channel [open $launcher r]
set text [read $channel]
close $channel
set old_dir {variable dir [file dirname [file normalize [info script]]]}
set old_elf {variable elf [file join $dir build mlkem_ps.elf]}
foreach line [list $old_dir $old_elf] {
    if {[string first $line $text] < 0} {
        error "launch_mlkem.tcl changed; update run_nodeB.tcl"
    }
}
set text [string map [list \
    $old_dir [list variable dir [file dirname $launcher]] \
    $old_elf [list variable elf [file join $here build mlkem_ps_nodeB.elf]]] $text]
eval $text
