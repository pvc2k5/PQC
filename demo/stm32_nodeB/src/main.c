/* Node B trên STM32F405: cùng giao thức và encaps_handler.c với bản Zynq.
 * Chỉ khác lớp phần cứng. */
#include "app/firmware_loop.h"
#include "app/protocol.h"
#include "stm32_support.h" /* bridge_cycles, bridge_wipe, cấu hình board */
#include "platform_time.h"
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

static void board_init(void)
{
    /* Chuyển về HSI trước, không phụ thuộc thạch anh trên board. */
    RCC_CR |= 1U;
    while (!(RCC_CR & 2U)) { }
    RCC_CFGR &= ~3U;
    while (RCC_CFGR & 12U) { }
    RCC_CFGR = 0U;
    RCC_CR &= ~((1U << 24) | (1U << 16));
    while (RCC_CR & (1U << 25)) { } /* Chờ PLL tắt hẳn rồi mới cấu hình lại. */
    /* PLLSRC = HSI, M = 16, N = 336, P = 2, Q = 7. Bit 29 giữ giá trị reset. */
    RCC_PLLCFGR = (1U << 29) | (7U << 24) | (BOARD_PLLP_BITS << 16) | (336U << 6) | 16U;
    RCC_CR |= 1U << 24;
    while (!(RCC_CR & (1U << 25))) { }
    /* Tăng wait state Flash, bật prefetch và cache TRƯỚC khi tăng xung nhịp. */
    FLASH_ACR = (1U << 10) | (1U << 9) | (1U << 8) | BOARD_FLASH_WS;
    while ((FLASH_ACR & 0xFU) != BOARD_FLASH_WS) { }
    RCC_CFGR = (BOARD_PPRE2 << 13) | (BOARD_PPRE1 << 10); /* AHB chia 1, đặt bộ chia APB trước */
    RCC_CFGR |= 2U;                                       /* SW = PLL */
    while ((RCC_CFGR & 0xCU) != 0x8U) { }
    /* Bộ đếm chu kỳ DWT, dùng để đo riêng thời gian Encaps. */
    DEMCR |= 1U << 24;      /* TRCENA */
    BRIDGE_DWT_CYCCNT = 0U;
    DWT_CTRL |= 1U;         /* CYCCNTENA */
    REG32(0xE000ED08U) = 0x08000000U; /* VTOR: bảng vector ở đầu Flash. */
    __asm volatile ("dsb\n\tisb" ::: "memory");
    RCC_AHB1ENR |= 1U;           /* GPIOA */
    RCC_APB1ENR |= 1U;           /* TIM2 */
    RCC_APB1RSTR |= 1U;
    RCC_APB1RSTR &= ~1U;
    RCC_APB2ENR |= 1U << 4;      /* USART1 */
    (void)RCC_APB2ENR;
    RCC_APB2RSTR |= 1U << 4;
    RCC_APB2RSTR &= ~(1U << 4);
    /* Chỉ sửa PA9 (TX) và PA10 (RX), AF7. PA13/PA14 vẫn dành cho ST-LINK. */
    GPIOA_MODER = (GPIOA_MODER & ~0x3C0000U) | 0x280000U;
    GPIOA_OTYPER &= ~0x600U;
    GPIOA_SPEEDR = (GPIOA_SPEEDR & ~0x3C0000U) | 0x140000U;
    GPIOA_PUPDR = (GPIOA_PUPDR & ~0x3C0000U) | 0x100000U; /* Kéo lên chân RX PA10. */
    GPIOA_AFRH = (GPIOA_AFRH & ~0xFF0U) | 0x770U;
    UART_CR1 = 0U; UART_CR2 = 0U; UART_CR3 = 0U;
    /* OVER8 = 0 nên BRR = PCLK / baud (làm tròn). 84 MHz / 115200 = 729, sai số +0,02%. */
    UART_BRR = (BOARD_UART_PCLK_HZ + BRIDGE_BAUD / 2U) / BRIDGE_BAUD;
    UART_CR1 = (1U << 13) | (1U << 3) | (1U << 2);
    TIM2_PSC = BOARD_TIMCLK_HZ / 1000000U - 1U; TIM2_ARR = 0xFFFFFFFFU;
    TIM2_EGR = 1U; TIM2_CR1 = 1U; /* TIM2 đếm micro giây. */
}

static uint32_t last_us, milliseconds, remainder_us;

/* TIM2 chạy 1 MHz và tràn sau 71 phút, nên cộng dồn để mốc ms luôn liên tục. */
static uint32_t monotonic_ms(void)
{
    uint32_t now = TIM2_CNT;
    uint32_t total = remainder_us + (uint32_t)(now - last_us);
    last_us = now;
    milliseconds += total / 1000U;
    remainder_us = total % 1000U;
    return milliseconds;
}

uint32_t platform_ticks(void) { return bridge_cycles(); }
uint32_t platform_ticks_hz(void) { return BOARD_SYSCLK_HZ; }

static void uart_send(const uint8_t *p, size_t n)
{
    while (n--) {
        while (!(UART_SR & (1U << 7))) { }
        UART_DR = *p++;
    }
    while (!(UART_SR & (1U << 6))) { }
}

static uint8_t transmit[PROTOCOL_MAX_FRAME];

int main(void)
{
    board_init();
    last_us = TIM2_CNT;
    firmware_loop_init();
    for (;;) {
        uint32_t sr = UART_SR;
        size_t length;
        uint8_t byte;
        firmware_loop_expire(monotonic_ms());
        if (!(sr & ((1U << 5) | 15U))) { continue; }
        byte = (uint8_t)UART_DR; /* đọc SR rồi DR để xóa cờ RXNE và các cờ lỗi */
        if (sr & 15U) { firmware_loop_transport_error(); continue; }
        length = firmware_loop_feed(byte, monotonic_ms(), transmit, sizeof transmit);
        if (length != 0U) {
            uart_send(transmit, length);
            bridge_wipe(transmit, sizeof transmit);
        }
    }
}
