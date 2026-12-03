#ifndef PLATFORM_TIME_H
#define PLATFORM_TIME_H

#include <stdint.h>

/** @return Giá trị bộ đếm chạy liên tục, lấy theo modulo 2^32. */
uint32_t platform_ticks(void);

/** @return Tần số bộ đếm (Hz), 0 nếu không đo được thời gian. */
uint32_t platform_ticks_hz(void);

#endif
