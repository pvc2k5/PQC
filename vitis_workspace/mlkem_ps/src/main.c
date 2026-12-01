#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "app/firmware_loop.h"
#include "app/protocol.h"
#include "app/session.h"
#include "board_config.h"
#include "drivers/uart_transport.h"
#include "xiltimer.h"
#include "verify.h"

static uint8_t transmit_buffer[PROTOCOL_MAX_FRAME];

/** @return Monotonic BSP elapsed time in milliseconds, reduced modulo 2^32. */
static uint32_t monotonic_ms(void)
{
    XTime ticks;
    XTime_GetTime(&ticks);
    return (uint32_t)(ticks * 1000U / COUNTS_PER_SECOND);
}

int main(void)
{
    uint8_t received_byte;
    int received;
    size_t response_length;

    firmware_loop_init();
    session_init();
    if (uart_transport_init() != 0)
    {
        while (1)
        {
        }
    }

    while (1)
    {
        firmware_loop_expire(monotonic_ms());
        received = uart_transport_read(&received_byte, 1U);
        if (received < 0)
        {
            firmware_loop_transport_error();
            if (session_reset_checked() != SESSION_STATUS_OK)
                session_reset();
            mlk_zeroize(transmit_buffer, sizeof transmit_buffer);
            continue;
        }
        if (received == 0)
            continue;

        response_length = firmware_loop_feed(received_byte, monotonic_ms(),
                                             transmit_buffer, sizeof transmit_buffer);
        if (response_length != 0U)
        {
            if (uart_transport_write(transmit_buffer, response_length, UART_TX_TIMEOUT_MS) != 0)
            {
                firmware_loop_transport_error();
                if (session_reset_checked() != SESSION_STATUS_OK)
                    session_reset();
            }
        }
        mlk_zeroize(transmit_buffer, sizeof transmit_buffer);
    }
}
