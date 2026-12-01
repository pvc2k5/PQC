#ifndef MLKEM768_H
#define MLKEM768_H

#include <stdint.h>
#include "mlkem768_params.h"

typedef uint8_t mlkem768_public_key[MLKEM768_PUBLIC_KEY_BYTES];
typedef uint8_t mlkem768_secret_key[MLKEM768_SECRET_KEY_BYTES];
typedef uint8_t mlkem768_ciphertext[MLKEM768_CIPHERTEXT_BYTES];
typedef uint8_t mlkem768_shared_secret[MLKEM768_SHARED_SECRET_BYTES];
typedef uint8_t mlkem768_seed[MLKEM768_SEED_BYTES];

typedef enum
{
  MLKEM768_OK = 0,
  MLKEM768_ERR_RNG = -1,
  MLKEM768_ERR_INVALID_PK = -2,
  MLKEM768_ERR_INVALID_SK = -3,
  MLKEM768_ERR_INVALID_ARGUMENT = -4
} mlkem768_status;

/* KeyGen, Encaps, and Decaps are implemented.
 * Every buffer must have the declared capacity and must not overlap another buffer.
 * C array parameters decay to pointers, so functions cannot check buffer capacity.
 * A NULL pointer returns MLKEM768_ERR_INVALID_ARGUMENT.
 * If a function returns a nonzero status, callers must not use its output buffers.
 */

/* Obtains d and z from the RNG provider, then generates pk and the expanded secret key sk.
 * Returns MLKEM768_OK, MLKEM768_ERR_INVALID_ARGUMENT, or MLKEM768_ERR_RNG.
 * On RNG failure, clears pk/sk; for NULL arguments, returns before using buffers or the RNG.
 */
int mlkem768_keygen(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                    uint8_t sk[MLKEM768_SECRET_KEY_BYTES]);

/* Checks that pk coefficients are in [0,q), obtains 32 bytes of m from the RNG, then creates ct and k.
 * Returns MLKEM768_OK, MLKEM768_ERR_INVALID_ARGUMENT, MLKEM768_ERR_INVALID_PK,
 * or MLKEM768_ERR_RNG.
 * Rejects an invalid key before using the RNG. Clears ct/k if pk is invalid or the RNG fails.
 * For NULL arguments, returns before using buffers or the RNG.
 */
int mlkem768_encaps(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                    uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                    const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES]);

/* Checks H(pk) in sk and derives k_prime without using the RNG.
 * A mismatching ciphertext uses implicit rejection but still returns MLKEM768_OK;
 * MLKEM768_OK must not be interpreted as meaning that the ciphertext was authenticated.
 * Returns MLKEM768_OK, MLKEM768_ERR_INVALID_ARGUMENT, or MLKEM768_ERR_INVALID_SK.
 * If the hash check fails, clears k_prime and returns MLKEM768_ERR_INVALID_SK.
 */
int mlkem768_decaps(uint8_t k_prime[MLKEM768_SHARED_SECRET_BYTES],
                    const uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                    const uint8_t sk[MLKEM768_SECRET_KEY_BYTES]);

#endif /* MLKEM768_H */
