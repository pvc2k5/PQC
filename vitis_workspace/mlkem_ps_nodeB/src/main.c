/* Firmware Node B: ML-KEM-768 Encaps trên PS của Zynq-7000 (Cortex-A9).
 * Không truy cập bộ tăng tốc trên PL. */
#include <stddef.h>
#include <stdint.h>

#include "app/firmware_loop.h"
#include "app/protocol.h"
#include "board_config.h"
#include "drivers/uart_transport.h"
#include "platform_time.h"
#include "verify.h"
#include "xiltimer.h"

static uint8_t transmit_buffer[PROTOCOL_MAX_FRAME];

uint32_t platform_ticks(void)
{
    XTime ticks;
    XTime_GetTime(&ticks);
    return (uint32_t)ticks;
}

uint32_t platform_ticks_hz(void)
{
    return (uint32_t)COUNTS_PER_SECOND;
}

static uint32_t monotonic_ms(void)
{
    XTime ticks;
    XTime_GetTime(&ticks);
    return (uint32_t)(ticks * 1000U / COUNTS_PER_SECOND);
}

int main(void)
{
    uint8_t byte;
    int received;
    size_t length;

    firmware_loop_init();
    if (uart_transport_init() != 0)
    {
        while (1)
        {
        }
    }
    while (1)
    {
        firmware_loop_expire(monotonic_ms());
        received = uart_transport_read(&byte, 1U);
        if (received < 0)
        {
            firmware_loop_transport_error();
            continue;
        }
        if (received == 0)
            continue;
        length = firmware_loop_feed(byte, monotonic_ms(), transmit_buffer,
                                    sizeof transmit_buffer);
        if (length != 0U)
        {
            if (uart_transport_write(transmit_buffer, length, UART_TX_TIMEOUT_MS) != 0)
                firmware_loop_transport_error();
            mlk_zeroize(transmit_buffer, sizeof transmit_buffer);
        }
    }
}
