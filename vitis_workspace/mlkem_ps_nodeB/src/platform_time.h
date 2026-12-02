#ifndef PLATFORM_TIME_H
#define PLATFORM_TIME_H

#include <stdint.h>

/** @return Free-running counter reduced modulo 2^32. */
uint32_t platform_ticks(void);

/** @return Counter frequency in Hz, or zero when timing is unavailable. */
uint32_t platform_ticks_hz(void);

#endif
