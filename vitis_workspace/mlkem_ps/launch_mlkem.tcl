# ML-KEM PS volatile JTAG download for the EBAZ4205 (xc7z010).
#
# Runs in two ways:
#   * Vitis IDE: launch.json -> attachToRunningTargetOptions.executeScript.
#   * Command line: xsdb launch_mlkem.tcl --standalone
#     (my_tool\flash_mlkem.ps1 does this, then pings the board).
# Every path is relative to this file, so the workspace can move.
# Nothing is written to SD, NAND or QSPI; a power cycle restores the SD boot.
#
# Why this sequence is needed on this board:
#   The boot-mode straps select SD boot (SLCR BOOT_MODE = 5) and the SD card
#   boots PYNQ Linux. After every power-on, system reset or watchdog reset both
#   Cortex-A9 cores run Linux/U-Boot, PS DMA masters (Ethernet, SD, USB, DMAC)
#   keep writing DDR, and the PL holds the PYNQ overlay. Running ps7_init (which
#   soft-resets the DDR controller) or reprogramming the PL underneath that live
#   system hangs the AXI interconnect: "Memory write error ... AP transaction
#   timeout", DAP sticky errors and "Cannot halt processor core". The previous
#   script also left the Linux system watchdog and DMA masters untouched.
#
#   In addition, the current bitstream never answers AXI accesses at
#   0x40000000 (proc_sys_reset aux_reset_in is tied to 0 while it is active
#   low, so the AXI interconnect and keygen stay in reset). The first firmware
#   access to the PL (RESET_SESSION, KEYGEN, or a UART error recovery) wedges
#   CPU0 so it can no longer be halted. That is why the first download worked
#   and every later one failed. This script detects a wedged core and resets
#   the PS before downloading again.
#
#   So this script first gets both cores halted, quiesces the PS, and only then
#   programs the PL, initializes the PS and downloads the ELF.

namespace eval mlkem {
    variable dir [file dirname [file normalize [info script]]]
    variable bitstream [file join $dir _ide bitstream mlkem_keygen_uart.bit]
    variable psinit [file join $dir _ide psinit ps7_init.tcl]
    variable elf [file join $dir build mlkem_ps.elf]
    variable hw_url tcp:127.0.0.1:3121
    variable standalone [expr {[info exists ::argv] && [lsearch -exact $::argv --standalone] >= 0}]
    variable cpu_filter {name =~ "*Cortex-A9*#%d"}
    variable apu_filter {name =~ "APU*"}
    variable fpga_filter {name =~ "xc7z0*"}
}

proc mlkem::log {message} {
    puts "\[mlkem\] $message"
    flush stdout
}

# Return the target properties matching filter, or an empty list.
proc mlkem::find {filter} {
    if {[catch {targets -target-properties -nocase -filter $filter} found]} {
        return {}
    }
    return $found
}

# Select the first target matching filter, retrying while hw_server rescans.
proc mlkem::select {filter {timeout_ms 5000}} {
    set waited 0
    while {1} {
        if {![catch {targets -set -nocase -filter $filter} result]} {
            return
        }
        if {$waited >= $timeout_ms} {
            error "no target matches {$filter}: $result"
        }
        after 100
        incr waited 100
    }
}

proc mlkem::cpu_filter {core} {
    variable cpu_filter
    return [format $cpu_filter $core]
}

proc mlkem::cpu_suspended {core} {
    set found [find [cpu_filter $core]]
    if {[llength $found] == 0} {
        return 0
    }
    set props [lindex $found 0]
    return [expr {[dict exists $props suspended] && [dict get $props suspended]}]
}

proc mlkem::cpu_state {core} {
    set found [find [cpu_filter $core]]
    if {[llength $found] == 0} {
        return "not visible"
    }
    set props [lindex $found 0]
    if {[dict exists $props state_reason]} {
        return [dict get $props state_reason]
    }
    return "unknown"
}

# Try to halt one core; tolerate "already stopped" and transient errors.
proc mlkem::halt_core {core attempts delay_ms} {
    for {set attempt 1} {$attempt <= $attempts} {incr attempt} {
        if {[cpu_suspended $core]} {
            return 1
        }
        if {![catch {targets -set -nocase -filter [cpu_filter $core]}]} {
            catch {stop}
        }
        after $delay_ms
    }
    return [cpu_suspended $core]
}

proc mlkem::halt_both {attempts delay_ms} {
    set ok 1
    foreach core {0 1} {
        if {![halt_core $core $attempts $delay_ms]} {
            set ok 0
        }
    }
    return $ok
}

# Wait until hw_server reports the APU; try harmless recoveries meanwhile.
proc mlkem::wait_for_apu {} {
    variable apu_filter
    for {set attempt 0} {$attempt < 100} {incr attempt} {
        if {[llength [find $apu_filter]] > 0} {
            return
        }
        if {$attempt == 20} {
            log "APU not visible yet; asking hw_server to open the JTAG cable"
            catch {jtag targets -open -filter {level == 0}}
        }
        if {$attempt == 40} {
            log "APU still not visible; trying a DAP reset"
            if {![catch {targets -set -nocase -filter {name =~ "*DAP*"}}]} {
                catch {rst -dap}
            }
        }
        after 200
    }
    puts "=== JTAG chain ==="
    catch {puts [jtag targets]}
    puts "=== Debug targets ==="
    catch {puts [targets]}
    error "The ARM DAP/APU is not visible. The PS interconnect is hung or\
           the BootROM has not enabled JTAG. Power-cycle the board (best with\
           the SD card removed, so PYNQ Linux does not boot) and run again."
}

# Right after a PS reset: issue "stop" on both cores every 25 ms so they are
# caught in the BootROM/FSBL, before U-Boot/Linux start from the SD card.
proc mlkem::catch_cores_after_reset {timeout_ms} {
    set halted {}
    set start [clock milliseconds]
    while {[clock milliseconds] - $start < $timeout_ms} {
        foreach core {0 1} {
            if {[lsearch -exact $halted $core] >= 0} {
                continue
            }
            if {[catch {targets -set -nocase -filter [cpu_filter $core]}]} {
                continue
            }
            if {![catch {stop} result] || [string match -nocase "*already*" $result]} {
                lappend halted $core
                log "CPU$core caught [expr {[clock milliseconds] - $start}] ms after PS reset"
            }
        }
        if {[llength $halted] == 2} {
            return 1
        }
        after 25
    }
    return [expr {[cpu_suspended 0] && [cpu_suspended 1]}]
}

# PS system reset through an SLCR write (PSS_RST_CTRL.SOFT_RST). This goes over
# the DAP memory port, which keeps working when a core is wedged on a dead PL
# AXI access and the core-debug APB port reports "APB AP transaction error";
# in that state "rst -system" refuses with "Cannot reset APU". The write itself
# reports a DAP error because the reset takes the DAP down with it; that is
# expected. "rst -system" is only the fallback.
proc mlkem::reset_ps {} {
    variable apu_filter
    select $apu_filter
    catch {mwr -force 0xF8000008 0x0000DF0D}
    catch {mwr -force 0xF8000200 0x00000001}
    if {[catch_cores_after_reset 10000]} {
        return 1
    }
    log "SLCR soft reset did not give halted cores; trying rst -system"
    if {[catch {select $apu_filter; rst -system} result]} {
        log "rst -system failed: $result"
    }
    return [catch_cores_after_reset 10000]
}

# Halt both CPUs. Normal case (Linux from SD, or our own app idling in its UART
# loop): a plain debug halt. A core stuck on an AXI access that the PL never
# answers cannot enter debug state ("Cannot halt processor core, timeout") and
# must not be reset on its own: "rst -processor" then leaves the AXI
# transaction pending and the next DDR write fails with "APB AP transaction
# error". Such a board needs a full PS reset.
proc mlkem::halt_cpus {} {
    if {[halt_both 5 100]} {
        log "Both Cortex-A9 cores halted"
        return
    }
    log "Cannot halt CPU0=[cpu_state 0], CPU1=[cpu_state 1] (core wedged on a\
         bus access); resetting the PS"
    if {[reset_ps]} {
        log "Both Cortex-A9 cores halted after PS reset"
        return
    }
    error "Cannot halt the Cortex-A9 cores (CPU0=[cpu_state 0],\
           CPU1=[cpu_state 1]). Power-cycle the board (best with the SD card\
           removed) and run again."
}

# Stop everything the SD-booted Linux/FSBL may have left running.
proc mlkem::quiesce_ps {} {
    variable apu_filter
    select $apu_filter
    mwr -force 0xF8000008 0x0000DF0D ;# SLCR unlock
    # System watchdog: ZKEY 0xABC, WDEN=0. Linux or the FSBL may have started it;
    # it would otherwise reset the board (and boot Linux again) while our app runs.
    mwr -force 0xF8005000 0x00ABC000
    # Isolate the PL before reprogramming: level shifters off, FCLK resets on.
    mwr -force 0xF8000900 0x00000000
    mwr -force 0xF8000240 0x0000000F
    # Pulse the resets of PS DMA masters so nothing writes DDR during ps7_init.
    set dma_resets {0xF800020C 0x00000001 0xF8000210 0x00000003 0xF8000214 0x000000F3 0xF8000218 0x00000033}
    foreach {register value} $dma_resets {
        mwr -force $register $value
    }
    after 10
    foreach {register value} $dma_resets {
        mwr -force $register 0x00000000
    }
    mwr -force 0xF8000004 0x0000767B ;# SLCR lock
    log "PS quiesced: system watchdog off, DMA masters reset, PL isolated"
}

proc mlkem::reset_cpu1 {} {
    if {[catch {
        select [cpu_filter 1]
        rst -processor
    } result]} {
        log "CPU1 reset skipped ($result); CPU1 stays halted"
    } else {
        log "CPU1 reset and left halted"
    }
}

proc mlkem::main {} {
    variable dir
    variable bitstream
    variable psinit
    variable elf
    variable hw_url
    variable apu_filter
    variable fpga_filter

    foreach required [list $bitstream $psinit $elf] {
        if {![file exists $required]} {
            error "Missing file: $required (build the mlkem_ps component first)"
        }
    }
    log "Component: $dir"
    log "Connecting to hw_server $hw_url"
    connect -url $hw_url
    wait_for_apu
    puts "=== Debug targets before download ==="
    puts [targets]

    halt_cpus
    quiesce_ps
    reset_cpu1

    log "Programming PL: [file tail $bitstream]"
    select $fpga_filter
    fpga -file $bitstream

    log "Running ps7_init and ps7_post_config"
    select $apu_filter
    # ps7_init.tcl defines globals (PCW_SILICON_VER_*), so it must run at level #0.
    uplevel #0 [list source $psinit]
    uplevel #0 ps7_init
    uplevel #0 ps7_post_config

    log "Downloading [file tail $elf] to CPU0"
    select [cpu_filter 0]
    rst -processor
    dow $elf
    con
    after 300
    log "CPU0 state: [cpu_state 0], CPU1 state: [cpu_state 1]"
    log "ELF downloaded and CPU0 running. UART1 115200 8N1 is ready for gui/nodeA/cli.py."
    # Marker parsed by my_tool\flash_mlkem.ps1 (xsdb.bat does not forward exit codes).
    puts "MLKEM_DOWNLOAD_OK"
}

if {[catch {mlkem::main} mlkem_error]} {
    puts "\[mlkem\] ERROR: $mlkem_error"
    puts "MLKEM_DOWNLOAD_FAILED"
    if {$mlkem::standalone} {
        catch {disconnect}
        exit 1
    }
    error "ML-KEM launch failed: $mlkem_error"
}
if {$mlkem::standalone} {
    catch {disconnect}
    exit 0
}
