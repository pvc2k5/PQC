#ifndef MLKEM768_INTERNAL_H
#define MLKEM768_INTERNAL_H

#include <stddef.h>
#include "mlkem768.h"

/* Accepts seeds directly for reproducible testing; not for application use.
 * Buffer and status-code contracts match the public API; these functions do not call the RNG.
 * d and z are independent 32-byte seeds. m is 32 random bytes.
 * Keep these seeds secret outside demonstrations.
 */
int mlkem768_keygen_internal(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                             uint8_t sk[MLKEM768_SECRET_KEY_BYTES],
                             const uint8_t d[MLKEM768_SEED_BYTES],
                             const uint8_t z[MLKEM768_SEED_BYTES]);

/* Validates pk as mlkem768_encaps() does, but accepts m directly and does not call the RNG. */
int mlkem768_encaps_internal(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                             uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                             const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                             const uint8_t m[MLKEM768_SEED_BYTES]);

/* RNG provider interface for the test setup; the supplied RNG is for testing only.
 * out must have room for outlen bytes. NULL is always an error, even when outlen is 0.
 * Returns MLKEM768_OK, MLKEM768_ERR_RNG, or MLKEM768_ERR_INVALID_ARGUMENT.
 * The test harness initializes/resets the provider; KEM functions do not reset it.
 */
int mlkem768_randombytes(uint8_t *out, size_t outlen);

#endif /* MLKEM768_INTERNAL_H */
