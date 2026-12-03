/* Vùng nhớ 32 KiB cho các biến tạm lớn của ML-KEM, để không nằm trên stack. */
#include "stm32_support.h"
static uint8_t arena[STM32_ARENA_CAP] __attribute__((aligned(32)));
static size_t used, peak;

void bridge_wipe(void *buffer, size_t length)
{
    volatile uint8_t *p = (volatile uint8_t *)buffer;
    while (length--) { *p++ = 0; }
}

void *stm32_arena_alloc(size_t size)
{
    size_t rounded;
    void *result;
    if (size > STM32_ARENA_CAP - 31U) { return NULL; }
    rounded = (size + 31U) & ~(size_t)31U;
    if (rounded > STM32_ARENA_CAP - used) { return NULL; }
    result = arena + used;
    used += rounded;
    if (used > peak) { peak = used; }
    return result;
}

void stm32_arena_reset(void)
{
    bridge_wipe(arena, used);
    used = 0;
}

size_t stm32_arena_peak(void) { return peak; }
