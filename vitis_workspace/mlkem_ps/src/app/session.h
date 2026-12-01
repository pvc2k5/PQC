#ifndef MLKEM_SESSION_H
#define MLKEM_SESSION_H

#include <stdint.h>

enum
{
    SESSION_STATUS_OK = 0,
    SESSION_STATUS_BAD_LENGTH = 1,
    SESSION_STATUS_NO_SESSION = 2,
    SESSION_STATUS_STALE_SESSION = 3,
    SESSION_STATUS_HW_ERROR = 4,
    SESSION_STATUS_TIMEOUT = 5,
    SESSION_STATUS_INVALID_SK = 6,
    SESSION_STATUS_UNSUPPORTED_COMMAND = 7
};

/** Initialize private key storage and the boot-local session ID counter. */
void session_init(void);

/** Invalidate and force-clear the active public key, secret key, and session ID. */
void session_reset(void);

/**
 * Invalidate the session and reset PL state with a bounded hardware wait.
 * @return SESSION_STATUS_OK, SESSION_STATUS_TIMEOUT, or SESSION_STATUS_HW_ERROR.
 */
int session_reset_checked(void);

/**
 * Invalidate the current key pair, then request PL KeyGen with caller-owned seeds.
 * @param seeds Input d || z buffer with 64 bytes.
 * @param session_id Output pointer receiving a nonzero boot-local ID on success.
 * @param pk Output buffer with capacity for 1184 public-key bytes.
 * @return A Section 4 status. Outputs are cleared on failure.
 */
int session_keygen(const uint8_t seeds[64], uint32_t *session_id, uint8_t pk[1184]);

/**
 * Decapsulate with the active expanded secret key.
 * @param session_id Boot-local ID associated with the active public key.
 * @param ct Input ciphertext buffer with 1088 bytes.
 * @param key Output buffer with capacity for 32 shared-secret bytes.
 * @return A Section 4 status. Output is cleared on failure.
 */
int session_decaps(uint32_t session_id, const uint8_t ct[1088], uint8_t key[32]);

#endif
