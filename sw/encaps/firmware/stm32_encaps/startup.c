/* Startup toi thieu: vector, khoi tao .data/.bss, goi main. */
#include <stdint.h>
extern uint32_t _estack, _sidata, _sdata, _edata, _sbss, _ebss;
extern int main(void);
void Reset_Handler(void);
static void Default_Handler(void) { for (;;) { __asm volatile ("nop"); } }

/* 16 vector Cortex-M + 86 IRQ: du cho ca F411 va F405; khong bat IRQ. */
__attribute__((section(".isr_vector"), used))
const uintptr_t vectors[102] = {
    (uintptr_t)&_estack, (uintptr_t)Reset_Handler,
    [2 ... 101] = (uintptr_t)Default_Handler
};
void Reset_Handler(void)
{
    uint32_t *source = &_sidata, *dest;
    for (dest = &_sdata; dest < &_edata;) { *dest++ = *source++; }
    for (dest = &_sbss; dest < &_ebss;) { *dest++ = 0; }
    (void)main();
    Default_Handler();
}
