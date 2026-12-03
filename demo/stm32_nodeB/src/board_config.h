/* Cấu hình STM32F405: PLL 168 MHz từ HSI, USART1 PA9 TX / PA10 RX, 115200 baud. */
#ifndef STM32_BOARD_CONFIG_H
#define STM32_BOARD_CONFIG_H

#if defined(BRIDGE_F405)
#define BRIDGE_ON_MCU 1
#else
#define BRIDGE_ON_MCU 0 /* bản test chạy trên PC */
#endif

/* Nguồn PLL là HSI 16 MHz nên không phụ thuộc thạch anh trên board.
 * VCO = 16 / M(16) * N(336) = 336 MHz, P = 2 cho 168 MHz. */
#define BOARD_SYSCLK_HZ    168000000U
#define BOARD_PLLP_BITS    0U        /* P = 2 */
#define BOARD_PPRE1        5U        /* APB1 = HCLK / 4 = 42 MHz */
#define BOARD_PPRE2        4U        /* APB2 = HCLK / 2 = 84 MHz */
#define BOARD_FLASH_WS     5U        /* 5 wait state ở 168 MHz */
#define BOARD_TIMCLK_HZ    84000000U /* timer APB1 chạy gấp đôi PCLK1 */
#define BOARD_UART_BASE    0x40011000U
#define BOARD_UART_PCLK_HZ 84000000U
#define BRIDGE_BAUD        115200U
#endif
