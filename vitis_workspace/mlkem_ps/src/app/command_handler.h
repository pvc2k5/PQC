#ifndef MLKEM_COMMAND_HANDLER_H
#define MLKEM_COMMAND_HANDLER_H

#include "protocol.h"

/**
 * Validate one request and form its single version 1 response.
 * @param request Complete input frame. Its payload remains caller-owned.
 * @param response Output frame storage with PROTOCOL_MAX_PAYLOAD capacity.
 * @return No value is returned. Invalid pointers are ignored.
 */
void command_handle(const protocol_frame_t *request, protocol_frame_t *response);

#endif
