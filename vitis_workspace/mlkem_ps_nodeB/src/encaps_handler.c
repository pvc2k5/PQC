/* Node B command set: PING and ENCAPS.
 * Frame parsing is shared with Node A (app/protocol.c, app/firmware_loop.c);
 * ML-KEM comes from sw/mlkem. This file is hardware independent. */
#include <string.h>

#include "command_handler.h"
#include "mlkem768_internal.h"
#include "platform_time.h"

#define COMMAND_PING 0x01U
#define COMMAND_ENCAPS 0x05U
#define COMMAND_RESPONSE 0x80U
#define PROTOCOL_VERSION 1U

#define STATUS_OK 0x00U
#define STATUS_BAD_LENGTH 0x01U
#define STATUS_HW_ERROR 0x04U
#define STATUS_UNSUPPORTED_COMMAND 0x07U
#define STATUS_INVALID_PK 0x08U

#define ENCAPS_REQUEST_BYTES (MLKEM768_PUBLIC_KEY_BYTES + MLKEM768_MESSAGE_BYTES)
#define CT_OFFSET 1U
#define KEY_OFFSET (CT_OFFSET + MLKEM768_CIPHERTEXT_BYTES)
#define TIMING_OFFSET (KEY_OFFSET + MLKEM768_SHARED_SECRET_BYTES)

static void write_u32_le(uint8_t bytes[4], uint32_t value)
{
    unsigned i;
    for (i = 0U; i < 4U; ++i)
        bytes[i] = (uint8_t)(value >> (8U * i));
}

static void respond_status(protocol_frame_t *response, uint8_t status)
{
    response->payload[0] = status;
    response->payload_length = 1U;
}

/* Request:  pk[1184] || m[32], m being fresh random bytes from the host.
 * Response: status || ct[1088] || ss[32] || ticks_le32 || ticks_hz_le32. */
static void handle_encaps(const protocol_frame_t *request, protocol_frame_t *response)
{
    const uint8_t *pk = request->payload;
    uint32_t start, elapsed;
    int status;

    if (request->payload_length != ENCAPS_REQUEST_BYTES)
    {
        respond_status(response, STATUS_BAD_LENGTH);
        return;
    }
    /* Includes the FIPS 203 modulus check of pk; excludes UART transfer. */
    start = platform_ticks();
    status = mlkem768_encaps_internal(response->payload + CT_OFFSET,
                                      response->payload + KEY_OFFSET,
                                      pk, pk + MLKEM768_PUBLIC_KEY_BYTES);
    elapsed = platform_ticks() - start;
    if (status != MLKEM768_OK)
    {
        memset(response->payload, 0, sizeof response->payload);
        respond_status(response, status == MLKEM768_ERR_INVALID_PK ? STATUS_INVALID_PK
                                                                   : STATUS_HW_ERROR);
        return;
    }
    response->payload[0] = STATUS_OK;
    write_u32_le(response->payload + TIMING_OFFSET, elapsed);
    write_u32_le(response->payload + TIMING_OFFSET + 4U, platform_ticks_hz());
    response->payload_length = (uint16_t)(TIMING_OFFSET + 8U);
}

void command_handle(const protocol_frame_t *request, protocol_frame_t *response)
{
    if (request == NULL || response == NULL)
        return;
    memset(response, 0, sizeof *response);
    response->command = (uint8_t)(request->command | COMMAND_RESPONSE);
    response->request_id = request->request_id;

    switch (request->command)
    {
    case COMMAND_PING:
        if (request->payload_length != 0U)
        {
            respond_status(response, STATUS_BAD_LENGTH);
            return;
        }
        response->payload[0] = STATUS_OK;
        response->payload[1] = PROTOCOL_VERSION;
        response->payload_length = 2U;
        return;
    case COMMAND_ENCAPS:
        handle_encaps(request, response);
        return;
    default:
        respond_status(response, STATUS_UNSUPPORTED_COMMAND);
        return;
    }
}
