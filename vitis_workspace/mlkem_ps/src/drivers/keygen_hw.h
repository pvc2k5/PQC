#ifndef KEYGEN_HW_H
#define KEYGEN_HW_H
#include <stdint.h>

enum
{
    KEYGEN_HW_ERROR = -1,
    KEYGEN_HW_TIMEOUT = -2,
    KEYGEN_HW_INVALID_ARGUMENT = -3
};
/* Last PL ERROR_CODE captured before recovery. zero after success/no hardware error. */
extern volatile uint32_t keygen_hw_last_error_code;
/**
 * @param d Input seed d with 32 bytes.
 * @param z Input seed z with 32 bytes.
 * @param pk Output buffer with capacity for 1184 public key bytes.
 * @param sk Output buffer with capacity for 2400 secret key bytes.
 * @param timeout_ms Elapsed wall clock limit in milliseconds.
 * @return Zero on complete output, KEYGEN_HW_TIMEOUT on deadline expiry, KEYGEN_HW_ERROR on PL failure, or KEYGEN_HW_INVALID_ARGUMENT for a null buffer. Non-null output buffers are zero on failure.
 */
int keygen_hw_run(const uint8_t d[32], const uint8_t z[32], uint8_t pk[1184], uint8_t sk[2400], uint32_t timeout_ms);
/**
 * @param timeout_ms Maximum elapsed wait in milliseconds.
 * @return Zero when reset leaves BUSY, DONE, ERROR, and RESULTS_VALID clear, or KEYGEN_HW_TIMEOUT when the deadline expires.
 */
int keygen_hw_reset(uint32_t timeout_ms);
#endif
