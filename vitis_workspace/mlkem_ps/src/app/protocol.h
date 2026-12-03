#ifndef MLKEM_PROTOCOL_H
#define MLKEM_PROTOCOL_H
#include <stddef.h>
#include <stdint.h>

#define PROTOCOL_MAX_PAYLOAD 1280u
#define PROTOCOL_MAX_FRAME (PROTOCOL_MAX_PAYLOAD + 14u)

/** One parsed application frame with payload storage owned by the caller. */
typedef struct
{
    uint8_t command;
    uint32_t request_id;
    uint16_t payload_length;
    uint8_t payload[PROTOCOL_MAX_PAYLOAD];
} protocol_frame_t;

/** Bounded byte-stream parser state. Initialize to zero before first use. */
typedef struct
{
    uint8_t data[PROTOCOL_MAX_FRAME];
    size_t length;
} protocol_decoder_t;

/**
 * Discard a decoder's partial candidate.
 * @param decoder Pointer to parser state. NULL is ignored.
 * @return No value is returned.
 */
void protocol_reset(protocol_decoder_t *decoder);

/**
 * Add one received byte to the bounded parser.
 * @param decoder In/out parser state initialized to zero or by protocol_reset.
 * @param byte Input UART byte.
 * @param out Output frame storage with room for PROTOCOL_MAX_PAYLOAD bytes.
 *            It is written only when a complete valid frame is returned.
 * @return 1 when out contains a complete frame. Returns 0 for partial input,
 *         discarded input, or invalid pointers. The caller applies timeout.
 */
int protocol_feed(protocol_decoder_t *decoder, uint8_t byte, protocol_frame_t *out);

/**
 * Encode one protocol version 1 frame.
 * @param frame Input frame. Request ID must be nonzero and payload length
 *              must not exceed PROTOCOL_MAX_PAYLOAD.
 * @param out Output buffer with at least capacity bytes available.
 * @param capacity Size of out in bytes. The required capacity is 14 plus the
 *                 payload length.
 * @return Encoded frame length in bytes. Returns 0 for invalid input or
 *         insufficient capacity. Output is not guaranteed on failure.
 */
size_t protocol_encode(const protocol_frame_t *frame, uint8_t *out, size_t capacity);
#endif
