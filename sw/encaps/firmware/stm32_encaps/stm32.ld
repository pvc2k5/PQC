/* Gioi han chung bao thu: 256 KiB Flash va 128 KiB SRAM lien tuc.
 * F405 co them CCM 64 KiB nhung ban nay khong su dung CCM.
 * 16 KiB danh cho stack; khong cap heap. */
ENTRY(Reset_Handler)
MEMORY {
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 256K
    RAM (rwx)  : ORIGIN = 0x20000000, LENGTH = 128K
}
_estack = ORIGIN(RAM) + LENGTH(RAM);
_stack_limit = _estack - 16K;
SECTIONS {
    .isr_vector : { KEEP(*(.isr_vector)) } > FLASH
    .text : { *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
    .ARM.extab : { *(.ARM.extab*) } > FLASH
    .ARM.exidx : { *(.ARM.exidx*) } > FLASH
    .data : {
        . = ALIGN(4); _sdata = .; *(.data*) . = ALIGN(4); _edata = .;
    } > RAM AT > FLASH
    _sidata = LOADADDR(.data);
    .bss (NOLOAD) : {
        . = ALIGN(32); _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .;
    } > RAM
    /DISCARD/ : { *(.comment) *(.note*) }
}
ASSERT(_ebss <= _stack_limit, "RAM khong du cho BSS + stack 16 KiB")
