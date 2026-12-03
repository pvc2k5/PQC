#include "command_handler.h"

#include <string.h>

#include "mlkem768_params.h"
#include "session.h"

#define COMMAND_PING 0x01U
#define COMMAND_KEYGEN 0x02U
#define COMMAND_DECAPS 0x03U
#define COMMAND_RESET_SESSION 0x04U
#define COMMAND_RESPONSE 0x80U
#define PROTOCOL_VERSION 1U

/**
 * @param bytes Input buffer containing four little-endian bytes.
 * @return Decoded unsigned 32-bit integer.
 */
static uint32_t read_u32_le(const uint8_t bytes[4])
{
    return (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
           ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
}

/**
 * @param bytes Output buffer with capacity for four bytes.
 * @param value Integer to encode in little-endian order.
 * @return No value is returned.
 */
static void write_u32_le(uint8_t bytes[4], uint32_t value)
{
    bytes[0] = (uint8_t)value;
    bytes[1] = (uint8_t)(value >> 8);
    bytes[2] = (uint8_t)(value >> 16);
    bytes[3] = (uint8_t)(value >> 24);
}

/**
 * @param response Output frame whose payload has protocol status storage.
 * @param status Section 4 response status value.
 * @return No value is returned.
 */
static void respond_status(protocol_frame_t *response, int status)
{
    response->payload[0] = (uint8_t)status;
    response->payload_length = 1U;
}

void command_handle(const protocol_frame_t *request, protocol_frame_t *response)
{
    uint32_t session_id;
    int status;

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
            respond_status(response, SESSION_STATUS_BAD_LENGTH);
            return;
        }
        response->payload[0] = SESSION_STATUS_OK;
        response->payload[1] = PROTOCOL_VERSION;
        response->payload_length = 2U;
        return;

    case COMMAND_KEYGEN:
        if (request->payload_length != MLKEM768_SEED_BYTES * 2U)
        {
            respond_status(response, SESSION_STATUS_BAD_LENGTH);
            return;
        }
        status = session_keygen(request->payload, &session_id, response->payload + 5U);
        if (status != SESSION_STATUS_OK)
        {
            memset(response->payload, 0, sizeof response->payload);
            respond_status(response, status);
            return;
        }
        response->payload[0] = SESSION_STATUS_OK;
        write_u32_le(response->payload + 1U, session_id);
        response->payload_length = 5U + MLKEM768_PUBLIC_KEY_BYTES;
        return;

    case COMMAND_DECAPS:
        if (request->payload_length != 4U + MLKEM768_CIPHERTEXT_BYTES)
        {
            respond_status(response, SESSION_STATUS_BAD_LENGTH);
            return;
        }
        session_id = read_u32_le(request->payload);
        status = session_decaps(session_id, request->payload + 4U,
                                response->payload + 1U);
        if (status != SESSION_STATUS_OK)
        {
            memset(response->payload, 0, sizeof response->payload);
            respond_status(response, status);
            return;
        }
        response->payload[0] = SESSION_STATUS_OK;
        response->payload_length = 1U + MLKEM768_SHARED_SECRET_BYTES;
        return;

    case COMMAND_RESET_SESSION:
        if (request->payload_length != 0U)
        {
            respond_status(response, SESSION_STATUS_BAD_LENGTH);
            return;
        }
        status = session_reset_checked();
        if (status == SESSION_STATUS_OK)
        {
            response->payload[0] = SESSION_STATUS_OK;
            response->payload_length = 1U;
        }
        else
        {
            respond_status(response, status);
        }
        return;

    default:
        respond_status(response, SESSION_STATUS_UNSUPPORTED_COMMAND);
        return;
    }
}
