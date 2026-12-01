#include "protocol.h"
#include <string.h>

#define PROTOCOL_MAGIC_FIRST 0xa5u
#define PROTOCOL_MAGIC_SECOND 0x5au
#define PROTOCOL_VERSION 1u
#define PROTOCOL_HEADER_SIZE 10u
#define PROTOCOL_CRC_SIZE 4u
#define CRC32_ISO_POLYNOMIAL 0xedb88320u

enum
{
    HEADER_INCOMPLETE = 0,
    HEADER_INVALID = -1,
    HEADER_READY = 1
};

/**
 * Compute reflected CRC-32/ISO-HDLC for frame bytes.
 * @param data Input bytes covered by the checksum.
 * @param length Number of input bytes.
 * @return Unsigned CRC value in host integer order.
 */
static uint32_t crc32_iso(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xffffffffu;
    size_t i;
    unsigned bit;
    for (i = 0; i < length; ++i)
    {
        crc ^= data[i];
        for (bit = 0; bit < 8; ++bit)
        {
            uint32_t mask = (uint32_t)-(int32_t)(crc & 1u);
            crc = (crc >> 1) ^ (CRC32_ISO_POLYNOMIAL & mask);
        }
    }
    return ~crc;
}

/**
 * Read a little-endian 16-bit integer.
 * @param data Input pointer to at least two bytes.
 * @return The decoded unsigned integer.
 */
static uint16_t read_u16_le(const uint8_t *data)
{
    return (uint16_t)data[0] | (uint16_t)((uint16_t)data[1] << 8);
}

/**
 * Read a little-endian 32-bit integer.
 * @param data Input pointer to at least four bytes.
 * @return The decoded unsigned integer.
 */
static uint32_t read_u32_le(const uint8_t *data)
{
    return (uint32_t)data[0] | ((uint32_t)data[1] << 8) |
           ((uint32_t)data[2] << 16) | ((uint32_t)data[3] << 24);
}

/**
 * Remove consumed bytes and retain the unresolved suffix.
 * @param decoder Parser state whose data buffer is compacted in place.
 * @param count Number of leading bytes to discard.
 * @return No value is returned.
 */
static void discard_prefix(protocol_decoder_t *decoder, size_t count)
{
    if (count >= decoder->length)
    {
        decoder->length = 0;
    }
    else
    {
        size_t remaining = decoder->length - count;
        memmove(decoder->data, decoder->data + count, remaining);
        decoder->length = remaining;
    }
}

/**
 * Align parser state with the next magic prefix.
 * @param decoder In/out parser state with arbitrary bytes at its head.
 * @return 1 when magic is aligned. Returns 0 when more input is needed.
 */
static int align_to_magic(protocol_decoder_t *decoder)
{
    size_t start;
    for (start = 0; start + 1 < decoder->length; ++start)
    {
        if (decoder->data[start] == PROTOCOL_MAGIC_FIRST &&
            decoder->data[start + 1] == PROTOCOL_MAGIC_SECOND)
        {
            if (start)
                discard_prefix(decoder, start);
            return 1;
        }
    }
    if (decoder->length && decoder->data[decoder->length - 1] == PROTOCOL_MAGIC_FIRST)
    {
        decoder->data[0] = PROTOCOL_MAGIC_FIRST;
        decoder->length = 1;
    }
    else
    {
        decoder->length = 0;
    }
    return 0;
}

/**
 * Validate a complete fixed header and read its payload length.
 * @param decoder Parser state aligned at the start of a candidate frame.
 * @param payload_length Output pointer written for a valid header.
 * @return HEADER_READY for a valid header. Returns HEADER_INCOMPLETE when
 *         more bytes are needed. Returns HEADER_INVALID after resynchronizing.
 */
static int read_payload_length(protocol_decoder_t *decoder, uint16_t *payload_length)
{
    uint16_t length;
    if (decoder->length < PROTOCOL_HEADER_SIZE)
        return HEADER_INCOMPLETE;
    length = read_u16_le(decoder->data + 8);
    if (decoder->data[2] != PROTOCOL_VERSION || length > PROTOCOL_MAX_PAYLOAD)
    {
        discard_prefix(decoder, 1);
        return HEADER_INVALID;
    }
    *payload_length = length;
    return HEADER_READY;
}

/**
 * Validate and consume a complete candidate frame.
 * @param decoder Parser state holding a complete candidate.
 * @param payload_length Validated payload size from the candidate header.
 * @param out Output frame storage written only when validation succeeds.
 * @return 1 when a valid frame was emitted. Returns 0 when the candidate is
 *         rejected and parser state has advanced for recovery.
 */
static int decode_candidate(protocol_decoder_t *decoder, uint16_t payload_length,
                            protocol_frame_t *out)
{
    size_t total = PROTOCOL_HEADER_SIZE + payload_length + PROTOCOL_CRC_SIZE;
    size_t checksum_offset = PROTOCOL_HEADER_SIZE + payload_length;
    uint32_t expected_crc = read_u32_le(decoder->data + checksum_offset);
    uint32_t request_id;

    if (crc32_iso(decoder->data + 2, 8u + payload_length) != expected_crc)
    {
        discard_prefix(decoder, 1);
        return 0;
    }
    request_id = read_u32_le(decoder->data + 4);
    if (!request_id)
    {
        discard_prefix(decoder, total);
        return 0;
    }
    out->command = decoder->data[3];
    out->request_id = request_id;
    out->payload_length = payload_length;
    if (payload_length)
        memcpy(out->payload, decoder->data + PROTOCOL_HEADER_SIZE, payload_length);
    discard_prefix(decoder, total);
    return 1;
}

void protocol_reset(protocol_decoder_t *decoder)
{
    if (decoder)
        decoder->length = 0;
}

int protocol_feed(protocol_decoder_t *decoder, uint8_t byte, protocol_frame_t *out)
{
    uint16_t payload_length;
    int header_status;
    size_t total;
    if (!decoder || !out)
        return 0;
    if (decoder->length == PROTOCOL_MAX_FRAME)
        discard_prefix(decoder, 1);
    decoder->data[decoder->length++] = byte;

    while (1)
    {
        if (!align_to_magic(decoder))
            return 0;
        header_status = read_payload_length(decoder, &payload_length);
        if (header_status == HEADER_INCOMPLETE)
            return 0;
        if (header_status == HEADER_INVALID)
            continue;
        total = PROTOCOL_HEADER_SIZE + payload_length + PROTOCOL_CRC_SIZE;
        if (decoder->length < total)
            return 0;
        if (decode_candidate(decoder, payload_length, out))
            return 1;
    }
}

size_t protocol_encode(const protocol_frame_t *frame, uint8_t *out, size_t capacity)
{
    size_t total, checksum_offset, i;
    uint32_t crc;
    if (!frame || !out || !frame->request_id || frame->payload_length > PROTOCOL_MAX_PAYLOAD)
        return 0;
    total = PROTOCOL_HEADER_SIZE + frame->payload_length + PROTOCOL_CRC_SIZE;
    if (capacity < total)
        return 0;

    out[0] = PROTOCOL_MAGIC_FIRST;
    out[1] = PROTOCOL_MAGIC_SECOND;
    out[2] = PROTOCOL_VERSION;
    out[3] = frame->command;
    for (i = 0; i < 4; ++i)
        out[4 + i] = (uint8_t)(frame->request_id >> (8 * i));
    out[8] = (uint8_t)frame->payload_length;
    out[9] = (uint8_t)(frame->payload_length >> 8);
    if (frame->payload_length)
        memcpy(out + PROTOCOL_HEADER_SIZE, frame->payload, frame->payload_length);
    crc = crc32_iso(out + 2, 8u + frame->payload_length);
    checksum_offset = PROTOCOL_HEADER_SIZE + frame->payload_length;
    for (i = 0; i < PROTOCOL_CRC_SIZE; ++i)
        out[checksum_offset + i] = (uint8_t)(crc >> (8 * i));
    return total;
}
