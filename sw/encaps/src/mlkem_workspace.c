/* Application scratch arena: single-thread only, reset around each KEM call.
 * Large upstream temporaries live in DDR/BSS, not the existing 8 KiB stack.
 * Free inside a call is deferred; upstream zeroizes each allocation on free.
 */
#include "mlkem_workspace.h"
#include <stdint.h>
#define ARENA_SIZE (128U * 1024U)
static uint8_t arena[ARENA_SIZE] __attribute__((aligned(32)));
static size_t used, peak;
void *mlkem_workspace_alloc(size_t size)
{
    size_t rounded;
    void *result;
    if (size > ARENA_SIZE - 31U) { return NULL; }
    rounded = (size + 31U) & ~(size_t)31U;
    if (rounded > ARENA_SIZE - used) { return NULL; }
    result = arena + used;
    used += rounded;
    if (used > peak) { peak = used; }
    return result;
}
void mlkem_workspace_reset(void)
{
    volatile uint8_t *p = arena;
    size_t i;
    for (i = 0; i < used; ++i) { p[i] = 0; }
    used = 0;
}
size_t mlkem_workspace_peak(void) { return peak; }
