/* Cau hinh xung nhip, UART va nhan build cho tung profile.
 * build.py truyen cac macro:
 *   BRIDGE_F411 / BRIDGE_F405 : chon chip
 *   BRIDGE_CLOCK_PLL          : bat PLL (84 MHz F411, 168 MHz F405); khong co -> HSI 16 MHz
 *   BRIDGE_BAUD=<so>          : toc do UART, mac dinh 115200
 *   BRIDGE_OPT_OS/O2/O3       : nhan muc toi uu bien dich, chi de bao cao
 * Ban build cho test tren PC khong dinh nghia chip: clock_hz = 0, khong do chu ky.
 */
#ifndef STM32_BOARD_CONFIG_H
#define STM32_BOARD_CONFIG_H

#if defined(BRIDGE_F411) || defined(BRIDGE_F405)
#define BRIDGE_ON_MCU 1
#else
#define BRIDGE_ON_MCU 0
#endif

#if BRIDGE_ON_MCU && defined(BRIDGE_CLOCK_PLL)
/* Nguon PLL la HSI 16 MHz de khong phu thuoc thach anh tren tung board.
 * VCO = 16 MHz / M(16) * N(336) = 336 MHz; Q = 7 -> 48 MHz (gioi han USB).
 * USART2 va TIM2 nam tren APB1; APB1 giu 42 MHz cho ca hai chip. */
#if defined(BRIDGE_F405)
#define BOARD_SYSCLK_HZ 168000000U
#define BOARD_PLLP_BITS 0U /* P = 2 -> 168 MHz */
#define BOARD_PPRE1     5U /* APB1 = HCLK / 4 = 42 MHz (toi da 42) */
#define BOARD_PPRE2     4U /* APB2 = HCLK / 2 = 84 MHz (toi da 84) */
#define BOARD_FLASH_WS  5U /* RM0090: 150-168 MHz, 2.7-3.6 V -> 5 WS */
#else
#define BOARD_SYSCLK_HZ 84000000U
#define BOARD_PLLP_BITS 1U /* P = 4 -> 84 MHz */
#define BOARD_PPRE1     4U /* APB1 = HCLK / 2 = 42 MHz (toi da 50) */
#define BOARD_PPRE2     0U /* APB2 = HCLK = 84 MHz (toi da 100) */
#define BOARD_FLASH_WS  2U /* RM0383: 64-90 MHz, 2.7-3.6 V -> 2 WS */
#endif
#define BOARD_PCLK1_HZ  42000000U
/* Khi bo chia APB1 khac 1, clock timer APB1 bang 2 x PCLK1. */
#define BOARD_TIMCLK_HZ (2U * BOARD_PCLK1_HZ)
#elif BRIDGE_ON_MCU
#define BOARD_SYSCLK_HZ 16000000U
#define BOARD_PCLK1_HZ  16000000U
#define BOARD_TIMCLK_HZ 16000000U
#else
#define BOARD_SYSCLK_HZ 0U /* host test: khong co clock MCU */
#endif

#ifndef BRIDGE_BAUD
#define BRIDGE_BAUD 115200U
#endif

/* Chon cong UART du lieu (build.py --uart):
 *   BRIDGE_UART_USART1: USART1, PA9 TX / PA10 RX, nam tren APB2 (84 MHz khi bat PLL)
 *   mac dinh          : USART2, PA2 TX / PA3 RX, nam tren APB1 (42 MHz khi bat PLL) */
#if defined(BRIDGE_UART_USART1)
#define BRIDGE_UART_NAME "USART1 PA9/PA10"
#else
#define BRIDGE_UART_NAME "USART2 PA2/PA3"
#endif
#if BRIDGE_ON_MCU
#if defined(BRIDGE_CLOCK_PLL)
#define BOARD_PCLK2_HZ 84000000U /* F405: HCLK/2; F411: HCLK/1 */
#else
#define BOARD_PCLK2_HZ 16000000U
#endif
#if defined(BRIDGE_UART_USART1)
#define BOARD_UART_BASE    0x40011000U
#define BOARD_UART_PCLK_HZ BOARD_PCLK2_HZ
#else
#define BOARD_UART_BASE    0x40004400U
#define BOARD_UART_PCLK_HZ BOARD_PCLK1_HZ
#endif
#endif

#if defined(BRIDGE_OPT_O3)
#define BRIDGE_OPT "O3"
#elif defined(BRIDGE_OPT_O2)
#define BRIDGE_OPT "O2"
#elif defined(BRIDGE_OPT_OS)
#define BRIDGE_OPT "Os"
#else
#define BRIDGE_OPT "host"
#endif

#endif
