#ifndef MLKEM_FIRMWARE_LOOP_H
#define MLKEM_FIRMWARE_LOOP_H

#include <stddef.h>
#include <stdint.h>

/** Clear parser state and all retained request/response frame storage. */
void firmware_loop_init(void);

/**
 * Consume one received UART byte and encode a reply when it completes a request.
 * @param byte Input UART byte.
 * @param now_ms Monotonic millisecond counter used for assembly expiry.
 * @param output Caller-owned output buffer with PROTOCOL_MAX_FRAME capacity.
 * @param capacity Available output capacity in bytes.
 * @return Encoded response length, or zero when more bytes are needed or output is too small.
 */
size_t firmware_loop_feed(uint8_t byte, uint32_t now_ms, uint8_t *output, size_t capacity);

/** Discard parser state after a UART overrun, framing, or parity error. */
void firmware_loop_transport_error(void);

/**
 * Discard an incomplete frame once at least 1000 ms have elapsed since its first byte.
 * @param now_ms Monotonic elapsed time in milliseconds.
 * @return No value is returned.
 */
void firmware_loop_expire(uint32_t now_ms);

#endif
