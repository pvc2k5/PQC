/* Hàm hỗ trợ riêng của bản STM32: vùng nhớ tạm, xóa bộ nhớ, bộ đếm chu kỳ. */
#ifndef STM32_SUPPORT_H
#define STM32_SUPPORT_H
#include <stddef.h>
#include <stdint.h>
#include "board_config.h"
#define MLK_CONFIG_FILE "stm32_mlkem_config.h"
#define STM32_ARENA_CAP (32U * 1024U)

/* Ghi 0 qua con trỏ volatile để trình biên dịch không bỏ bước xóa. */
void bridge_wipe(void *buffer, size_t length);
/* Xóa phần vùng nhớ tạm đã dùng và cấp phát lại từ đầu. */
void stm32_arena_reset(void);
size_t stm32_arena_peak(void);

/* Bộ đếm chu kỳ CPU (DWT CYCCNT). Bản chạy trên PC luôn trả 0. */
#if BRIDGE_ON_MCU
#define BRIDGE_DWT_CYCCNT (*(volatile uint32_t *)0xE0001004U)
static inline uint32_t bridge_cycles(void) { return BRIDGE_DWT_CYCCNT; }
#else
static inline uint32_t bridge_cycles(void) { return 0U; }
#endif
#endif
