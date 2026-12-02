#ifndef STM32_BRIDGE_H
#define STM32_BRIDGE_H
#include <stddef.h>
#include <stdint.h>
#include "board_config.h"
#define MLK_CONFIG_FILE "stm32_mlkem_config.h"
#if defined(BRIDGE_F411)
#define BRIDGE_BOARD "STM32F411"
#elif defined(BRIDGE_F405)
#define BRIDGE_BOARD "STM32F405"
#else
#define BRIDGE_BOARD "host-test"
#endif
#define BRIDGE_REQUEST_CAP 4096U
#define BRIDGE_RESPONSE_CAP 2048U
#define STM32_ARENA_CAP (32U * 1024U)

/* Xu ly mot JSON hoan chinh, tra so byte phan hoi (gom LF, khong gom NUL).
 * Buffer vao/ra phai rieng biet. Ham dung arena chung, khong reentrant.
 * Tra 0 neu buffer ra qua nho; khong tra goi bi cat ngan. */
size_t bridge_handle(const char *request, size_t length, char *response, size_t capacity);
void bridge_wipe(void *buffer, size_t length);
void stm32_arena_reset(void);
size_t stm32_arena_peak(void);

/* Bo dem chu ky CPU (DWT->CYCCNT) de do rieng thoi gian Encaps tren MCU.
 * main.c bat DWT luc khoi dong; ban host test luon tra 0. */
#if BRIDGE_ON_MCU
#define BRIDGE_DWT_CYCCNT (*(volatile uint32_t *)0xE0001004U)
static inline uint32_t bridge_cycles(void) { return BRIDGE_DWT_CYCCNT; }
#else
static inline uint32_t bridge_cycles(void) { return 0U; }
#endif

/* Ghep dong UART va bo dong loi; dung chung tren MCU va bai test PC. */
typedef struct {
    char bytes[BRIDGE_REQUEST_CAP];
    size_t used;
    uint32_t last_us;
    int dropping;
} bridge_rx;
/* Tra 1 neu da nhan LF, -1 neu dong bi loai, 0 neu con cho. */
int bridge_rx_push(bridge_rx *rx, unsigned char byte, int uart_error, uint32_t now_us);
#endif
