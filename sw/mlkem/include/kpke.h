#ifndef MLKEM768_KPKE_H
#define MLKEM768_KPKE_H

#include "mlkem768.h"

/* Internal K-PKE component; not an application-facing encryption API.
 * KeyGen, Encrypt, and Decrypt are implemented.
 * Buffers must have the declared sizes and must not overlap.
 * NULL returns MLKEM768_ERR_INVALID_ARGUMENT; valid inputs return MLKEM768_OK.
 * These functions do not call the RNG provider.
 * The KEM layer performs the key checks required by Encaps or Decaps.
 */
int mlkem768_kpke_keygen(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                         uint8_t sk_pke[MLKEM768_PKE_SECRET_KEY_BYTES],
                         const uint8_t d[MLKEM768_SEED_BYTES]);

int mlkem768_kpke_encrypt(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                          const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                          const uint8_t message[MLKEM768_MESSAGE_BYTES],
                          const uint8_t coins[MLKEM768_SEED_BYTES]);

/* Recovers a candidate message without authenticating the ciphertext or reporting validity.
 * Decaps must re-encrypt, then select the candidate key or the rejection key.
 */
int mlkem768_kpke_decrypt(uint8_t message[MLKEM768_MESSAGE_BYTES],
                          const uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                          const uint8_t sk_pke[MLKEM768_PKE_SECRET_KEY_BYTES]);

#endif /* MLKEM768_KPKE_H */
