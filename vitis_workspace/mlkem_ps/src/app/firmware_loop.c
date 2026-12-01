#include "firmware_loop.h"

#include <string.h>

#include "command_handler.h"
#include "protocol.h"
#include "verify.h"

#define FRAME_ASSEMBLY_TIMEOUT_MS 1000U

static protocol_decoder_t decoder;
static protocol_frame_t request_frame;
static protocol_frame_t response_frame;
static uint32_t frame_started_ms;

void firmware_loop_init(void)
{
    mlk_zeroize(&decoder, sizeof decoder);
    mlk_zeroize(&request_frame, sizeof request_frame);
    mlk_zeroize(&response_frame, sizeof response_frame);
    frame_started_ms = 0U;
}

void firmware_loop_transport_error(void)
{
    mlk_zeroize(&decoder, sizeof decoder);
    mlk_zeroize(&request_frame, sizeof request_frame);
    mlk_zeroize(&response_frame, sizeof response_frame);
    frame_started_ms = 0U;
}

void firmware_loop_expire(uint32_t now_ms)
{
    if (decoder.length != 0U &&
        (uint32_t)(now_ms - frame_started_ms) >= FRAME_ASSEMBLY_TIMEOUT_MS)
        firmware_loop_transport_error();
}

size_t firmware_loop_feed(uint8_t byte, uint32_t now_ms, uint8_t *output, size_t capacity)
{
    size_t encoded_length;

    if (output == NULL || capacity < PROTOCOL_MAX_FRAME)
        return 0U;
    firmware_loop_expire(now_ms);
    if (decoder.length == 0U)
        frame_started_ms = now_ms;
    if (!protocol_feed(&decoder, byte, &request_frame))
        return 0U;

    command_handle(&request_frame, &response_frame);
    encoded_length = protocol_encode(&response_frame, output, capacity);
    if (decoder.length < sizeof decoder.data)
        mlk_zeroize(decoder.data + decoder.length, sizeof decoder.data - decoder.length);
    mlk_zeroize(&request_frame, sizeof request_frame);
    mlk_zeroize(&response_frame, sizeof response_frame);
    if (decoder.length == 0U)
        frame_started_ms = 0U;
    return encoded_length;
}
