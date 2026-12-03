#ifndef UART_TRANSPORT_H
#define UART_TRANSPORT_H
#include <stddef.h>
#include <stdint.h>

enum
{
    UART_TRANSPORT_ERROR = -1,
    UART_TRANSPORT_TIMEOUT = -2,
    UART_TRANSPORT_NOT_INITIALIZED = -3
};
/**
 * Initialize UART1 using the BSP configuration with 115200 baud and normal mode.
 * @return Zero on success or UART_TRANSPORT_ERROR if initialization fails.
 */
int uart_transport_init(void);
/**
 * @param dst Destination buffer for available received bytes.
 * @param capacity Maximum bytes to copy into dst.
 * @return Byte count including zero when no data is ready, or a negative transport error.
 */
int uart_transport_read(uint8_t *dst, size_t capacity);
/**
 * @param src Source bytes to transmit.
 * @param length Number of bytes in src.
 * @param timeout_ms Maximum elapsed transmission time in milliseconds.
 * @return Zero after all bytes leave the transmitter or a negative transport error.
 */
int uart_transport_write(const uint8_t *src, size_t length, uint32_t timeout_ms);
#endif
