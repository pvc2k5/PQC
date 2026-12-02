/* Firmware bare-metal cho STM32F411/F405, UART du lieu USART1 PA9/PA10 hoac USART2 PA2/PA3.
 * Xung nhip: PLL tu HSI (84 MHz F411 / 168 MHz F405) hoac HSI 16 MHz,
 * chon luc build (xem board_config.h, build.py --clock).
 * Tra cuu thanh ghi: ST RM0383 (F411), RM0090 (F405), ARMv7-M ARM (DWT).
 * Khong can HAL, RTOS, heap, USB CDC hoac BSP cua Zynq. */
#include "encaps_service.h"
#define REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define RCC_CR       REG32(0x40023800U)
#define RCC_PLLCFGR  REG32(0x40023804U)
#define RCC_CFGR     REG32(0x40023808U)
#define FLASH_ACR    REG32(0x40023C00U)
#define DEMCR        REG32(0xE000EDFCU)
#define DWT_CTRL     REG32(0xE0001000U)
#define RCC_AHB1ENR  REG32(0x40023830U)
#define RCC_APB1RSTR REG32(0x40023820U)
#define RCC_APB1ENR  REG32(0x40023840U)
#define RCC_APB2RSTR REG32(0x40023824U)
#define RCC_APB2ENR  REG32(0x40023844U)
#define GPIOA_MODER  REG32(0x40020000U)
#define GPIOA_OTYPER REG32(0x40020004U)
#define GPIOA_SPEEDR REG32(0x40020008U)
#define GPIOA_PUPDR  REG32(0x4002000CU)
#define GPIOA_AFRL   REG32(0x40020020U)
#define GPIOA_AFRH   REG32(0x40020024U)
#define UART_SR     REG32(BOARD_UART_BASE + 0x00U)
#define UART_DR     REG32(BOARD_UART_BASE + 0x04U)
#define UART_BRR    REG32(BOARD_UART_BASE + 0x08U)
#define UART_CR1    REG32(BOARD_UART_BASE + 0x0CU)
#define UART_CR2    REG32(BOARD_UART_BASE + 0x10U)
#define UART_CR3    REG32(BOARD_UART_BASE + 0x14U)
#define TIM2_CR1    REG32(0x40000000U)
#define TIM2_EGR    REG32(0x40000014U)
#define TIM2_CNT    REG32(0x40000024U)
#define TIM2_PSC    REG32(0x40000028U)
#define TIM2_ARR    REG32(0x4000002CU)
static bridge_rx rx;
static char response[BRIDGE_RESPONSE_CAP];

static void board_init(void)
{
    /* Chuyen ve HSI truoc khi bo chia clock, khong phu thuoc thach anh board. */
    RCC_CR |= 1U;
    while (!(RCC_CR & 2U)) { }
    RCC_CFGR &= ~3U;
    while (RCC_CFGR & 12U) { }
    RCC_CFGR = 0U;
    RCC_CR &= ~((1U << 24) | (1U << 16));
    while (RCC_CR & (1U << 25)) { } /* Cho PLL tat han truoc khi cau hinh lai. */
#if defined(BRIDGE_CLOCK_PLL)
    /* PLLSRC = HSI, M = 16, N = 336, P theo chip, Q = 7; bit 29 giu gia tri reset. */
    RCC_PLLCFGR = (1U << 29) | (7U << 24) | (BOARD_PLLP_BITS << 16) | (336U << 6) | 16U;
    RCC_CR |= 1U << 24;
    while (!(RCC_CR & (1U << 25))) { }
    /* Tang wait state Flash va bat prefetch + I/D cache (ART) TRUOC khi tang clock. */
    FLASH_ACR = (1U << 10) | (1U << 9) | (1U << 8) | BOARD_FLASH_WS;
    while ((FLASH_ACR & 0xFU) != BOARD_FLASH_WS) { }
    RCC_CFGR = (BOARD_PPRE2 << 13) | (BOARD_PPRE1 << 10); /* AHB /1, chia APB truoc */
    RCC_CFGR |= 2U;                                       /* SW = PLL */
    while ((RCC_CFGR & 0xCU) != 0x8U) { }
#else
    FLASH_ACR = (1U << 10) | (1U << 9) | (1U << 8); /* 0 WS o 16 MHz, bat cache */
#endif
    /* Bo dem chu ky DWT: dung de do rieng thoi gian Encaps tren MCU. */
    DEMCR |= 1U << 24;      /* TRCENA */
    BRIDGE_DWT_CYCCNT = 0U;
    DWT_CTRL |= 1U;         /* CYCCNTENA */
    REG32(0xE000ED08U) = 0x08000000U; /* VTOR: vector tai dau Flash. */
    __asm volatile ("dsb\n\tisb" ::: "memory");
    RCC_AHB1ENR |= 1U;           /* GPIOA */
    RCC_APB1ENR |= 1U;           /* TIM2 */
    RCC_APB1RSTR |= 1U;
    RCC_APB1RSTR &= ~1U;
#if defined(BRIDGE_UART_USART1)
    RCC_APB2ENR |= 1U << 4;      /* USART1 */
    (void)RCC_APB2ENR;
    RCC_APB2RSTR |= 1U << 4;
    RCC_APB2RSTR &= ~(1U << 4);
    /* Chi sua PA9 (TX) / PA10 (RX), AF7; PA13/PA14 van danh cho ST-LINK/SWD. */
    GPIOA_MODER = (GPIOA_MODER & ~0x3C0000U) | 0x280000U;
    GPIOA_OTYPER &= ~0x600U;
    GPIOA_SPEEDR = (GPIOA_SPEEDR & ~0x3C0000U) | 0x140000U;
    GPIOA_PUPDR = (GPIOA_PUPDR & ~0x3C0000U) | 0x100000U; /* PA10 RX pull-up. */
    GPIOA_AFRH = (GPIOA_AFRH & ~0xFF0U) | 0x770U;
#else
    RCC_APB1ENR |= 1U << 17;     /* USART2 */
    (void)RCC_APB1ENR;
    RCC_APB1RSTR |= 1U << 17;
    RCC_APB1RSTR &= ~(1U << 17);
    /* Chi sua PA2 (TX) / PA3 (RX), AF7; PA13/PA14 van danh cho ST-LINK/SWD. */
    GPIOA_MODER = (GPIOA_MODER & ~0xF0U) | 0xA0U;
    GPIOA_OTYPER &= ~0xCU;
    GPIOA_SPEEDR = (GPIOA_SPEEDR & ~0xF0U) | 0x50U;
    GPIOA_PUPDR = (GPIOA_PUPDR & ~0xF0U) | 0x40U; /* PA3 RX pull-up. */
    GPIOA_AFRL = (GPIOA_AFRL & ~0xFF00U) | 0x7700U;
#endif
    UART_CR1 = 0U; UART_CR2 = 0U; UART_CR3 = 0U;
    /* OVER8 = 0: BRR = PCLK / baud (lam tron). USART1 @ 84 MHz/115200 -> 729 (+0,02%);
     * USART2 @ 42 MHz -> 365 (-0,11%); HSI 16 MHz -> 139 (-0,08%). */
    UART_BRR = (BOARD_UART_PCLK_HZ + BRIDGE_BAUD / 2U) / BRIDGE_BAUD;
    UART_CR1 = (1U << 13) | (1U << 3) | (1U << 2);
    TIM2_PSC = BOARD_TIMCLK_HZ / 1000000U - 1U; TIM2_ARR = 0xFFFFFFFFU;
    TIM2_EGR = 1U; TIM2_CR1 = 1U; /* TIM2 dem microsecond. */
}

static void uart_send(const char *p, size_t n)
{
    while (n--) {
        while (!(UART_SR & (1U << 7))) { }
        UART_DR = (uint8_t)*p++;
    }
    while (!(UART_SR & (1U << 6))) { }
}

int main(void)
{
    board_init();
    for (;;) {
        uint32_t sr = UART_SR;
        if (sr & ((1U << 5) | 15U)) {
            /* Doc SR roi DR de xoa co RXNE/ORE/FE/NE/PE theo reference manual. */
            unsigned char byte = (unsigned char)UART_DR;
            int done = bridge_rx_push(&rx, byte, (sr & 15U) != 0U, TIM2_CNT);
            if (done != 0) {
                if (done > 0) {
                    size_t length = bridge_handle(rx.bytes, rx.used, response, sizeof(response));
                    uart_send(response, length);
                    bridge_wipe(response, sizeof(response));
                } else {
                    static const char error[] = "{\"v\":1,\"type\":\"error\",\"code\":\"UART_FRAME\"}\n";
                    uart_send(error, sizeof(error) - 1U);
                }
                bridge_wipe(rx.bytes, rx.used); rx.used = 0;
            }
        }
    }
}
