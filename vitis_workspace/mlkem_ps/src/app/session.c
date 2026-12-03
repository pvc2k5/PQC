#include "session.h"

#include <string.h>

#include "board_config.h"
#include "drivers/keygen_hw.h"
#include "mlkem768.h"
#include "verify.h"

static uint8_t session_pk[MLKEM768_PUBLIC_KEY_BYTES];
static uint8_t session_sk[MLKEM768_SECRET_KEY_BYTES];
static uint32_t active_session_id;
static uint32_t last_session_id;
static int initialized;

static void invalidate_active_session(void)
{
    mlk_zeroize(session_pk, sizeof session_pk);
    mlk_zeroize(session_sk, sizeof session_sk);
    active_session_id = 0U;
}

void session_init(void)
{
    invalidate_active_session();
    if (!initialized)
        last_session_id = 0U;
    initialized = 1;
}

void session_reset(void)
{
    invalidate_active_session();
    initialized = 1;
}

int session_reset_checked(void)
{
    int result;
    invalidate_active_session();
    initialized = 1;
    result = keygen_hw_reset(KEYGEN_HW_TIMEOUT_MS);
    if (result == 0)
        return SESSION_STATUS_OK;
    if (result == KEYGEN_HW_TIMEOUT)
        return SESSION_STATUS_TIMEOUT;
    return SESSION_STATUS_HW_ERROR;
}

int session_keygen(const uint8_t seeds[64], uint32_t *session_id, uint8_t pk[1184])
{
    int result;
    uint32_t candidate_id;

    if (pk != NULL)
        mlk_zeroize(pk, MLKEM768_PUBLIC_KEY_BYTES);
    if (session_id != NULL)
        *session_id = 0U;
    invalidate_active_session();
    initialized = 1;
    if (seeds == NULL || session_id == NULL || pk == NULL)
        return SESSION_STATUS_BAD_LENGTH;
    if (last_session_id == UINT32_MAX)
        return SESSION_STATUS_HW_ERROR;

    result = keygen_hw_run(seeds, seeds + MLKEM768_SEED_BYTES,
                           session_pk, session_sk, KEYGEN_HW_TIMEOUT_MS);
    if (result != 0)
    {
        invalidate_active_session();
        if (result == KEYGEN_HW_TIMEOUT)
            return SESSION_STATUS_TIMEOUT;
        return SESSION_STATUS_HW_ERROR;
    }

    candidate_id = last_session_id + 1U;
    if (candidate_id == 0U)
    {
        invalidate_active_session();
        return SESSION_STATUS_HW_ERROR;
    }
    last_session_id = candidate_id;
    active_session_id = candidate_id;
    *session_id = candidate_id;
    memcpy(pk, session_pk, MLKEM768_PUBLIC_KEY_BYTES);
    return SESSION_STATUS_OK;
}

int session_decaps(uint32_t session_id, const uint8_t ct[1088], uint8_t key[32])
{
    int result;
    if (key != NULL)
        mlk_zeroize(key, MLKEM768_SHARED_SECRET_BYTES);
    if (key == NULL || ct == NULL)
        return SESSION_STATUS_BAD_LENGTH;
    if (!initialized || active_session_id == 0U)
        return SESSION_STATUS_NO_SESSION;
    if (session_id != active_session_id)
        return SESSION_STATUS_STALE_SESSION;

    result = mlkem768_decaps(key, ct, session_sk);
    if (result == MLKEM768_OK)
        return SESSION_STATUS_OK;
    mlk_zeroize(key, MLKEM768_SHARED_SECRET_BYTES);
    if (result == MLKEM768_ERR_INVALID_SK)
        return SESSION_STATUS_INVALID_SK;
    return SESSION_STATUS_HW_ERROR;
}
