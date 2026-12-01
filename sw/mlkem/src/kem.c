/* ML-KEM.KeyGen/Encaps/Decaps - FIPS 203, Algorithms 16-21.
 * The public interface handles input validation and obtains randomness from the provider.
 * Specification: https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf
 */
#include <string.h>
#include "kpke.h"
#include "mlkem768_internal.h"
#include "poly_k.h"
#include "symmetric.h"
#include "verify.h"

int mlkem768_keygen_internal(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                             uint8_t sk[MLKEM768_SECRET_KEY_BYTES],
                             const uint8_t d[MLKEM768_SEED_BYTES],
                             const uint8_t z[MLKEM768_SEED_BYTES])
{
  int status;
  if (pk == NULL || sk == NULL || d == NULL || z == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* K-PKE writes dkPKE directly to the first 1152 bytes of sk; no temporary copy is needed. */
  status = mlkem768_kpke_keygen(pk, sk, d);
  if (status != MLKEM768_OK)
  {
    mlk_zeroize(pk, MLKEM768_PUBLIC_KEY_BYTES);
    mlk_zeroize(sk, MLKEM768_SECRET_KEY_BYTES);
    return status;
  }

  /* Expanded secret-key layout: dkPKE || pk || H(pk) || z.
   * z is retained for Decaps implicit rejection; it does not affect pk.
   */
  memcpy(sk + MLKEM768_SK_PK_OFFSET, pk, MLKEM768_PUBLIC_KEY_BYTES);
  mlk_hash_h(sk + MLKEM768_SK_HASH_OFFSET, pk, MLKEM768_PUBLIC_KEY_BYTES);
  memcpy(sk + MLKEM768_SK_Z_OFFSET, z, MLKEM768_SEED_BYTES);
  return MLKEM768_OK;
}

int mlkem768_keygen(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                    uint8_t sk[MLKEM768_SECRET_KEY_BYTES])
{
  uint8_t seeds[2 * MLKEM768_SEED_BYTES];
  int status;
  if (pk == NULL || sk == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* Reads 64 bytes in one call and splits them into separate d and z halves.
   * This function does not seed or reset the RNG. The supplied RNG is for testing only.
   */
  status = mlkem768_randombytes(seeds, sizeof(seeds));
  if (status == MLKEM768_OK)
  {
    status = mlkem768_keygen_internal(pk, sk, seeds, seeds + MLKEM768_SEED_BYTES);
  }
  if (status != MLKEM768_OK)
  {
    /* Prevents callers from mistaking stale data for a new key when the RNG reports an error. */
    mlk_zeroize(pk, MLKEM768_PUBLIC_KEY_BYTES);
    mlk_zeroize(sk, MLKEM768_SECRET_KEY_BYTES);
  }
  mlk_zeroize(seeds, sizeof(seeds));
  return status;
}

/* FIPS 203 Section 7.2 modulus check: decode, reduce, and re-encode the 1152-byte t_hat.
 * Do not silently reduce an invalid pk modulo q and continue Encaps.
 * The 32-byte rho is a seed, not polynomial coefficient data, and is not checked here.
 */
static int check_public_key(const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES])
{
  mlk_polyvec decoded;
  uint8_t canonical[MLKEM768_PKE_SECRET_KEY_BYTES];
  int status;
  mlk_polyvec_frombytes(&decoded, pk);
  mlk_polyvec_reduce(&decoded);
  mlk_polyvec_tobytes(canonical, &decoded);
  status = mlk_ct_memcmp(pk, canonical, sizeof(canonical)) == 0
             ? MLKEM768_OK : MLKEM768_ERR_INVALID_PK;
  mlk_zeroize(&decoded, sizeof(decoded));
  mlk_zeroize(canonical, sizeof(canonical));
  return status;
}

/* Called only after pk has been checked; shared by both Encaps interfaces. */
static int encaps_checked(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                           uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                           const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                           const uint8_t m[MLKEM768_SEED_BYTES])
{
  uint8_t input[64], derived[64];
  int status;

  /* (K,r) = G(m || H(pk)); G is SHA3-512 and H is SHA3-256.
   * Uses m directly; it does not hash m separately before concatenating H(pk).
   */
  memcpy(input, m, MLKEM768_SEED_BYTES);
  mlk_hash_h(input + MLKEM768_SEED_BYTES, pk, MLKEM768_PUBLIC_KEY_BYTES);
  mlk_hash_g(derived, input, sizeof(input));
  status = mlkem768_kpke_encrypt(ct, pk, m, derived + MLKEM768_SHARED_SECRET_BYTES);
  if (status == MLKEM768_OK)
  {
    memcpy(k, derived, MLKEM768_SHARED_SECRET_BYTES);
  }
  mlk_zeroize(input, sizeof(input));
  mlk_zeroize(derived, sizeof(derived));
  return status;
}

int mlkem768_encaps_internal(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                             uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                             const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                             const uint8_t m[MLKEM768_SEED_BYTES])
{
  int status;
  if (ct == NULL || k == NULL || pk == NULL || m == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }
  status = check_public_key(pk);
  if (status == MLKEM768_OK)
  {
    status = encaps_checked(ct, k, pk, m);
  }
  if (status != MLKEM768_OK)
  {
    mlk_zeroize(ct, MLKEM768_CIPHERTEXT_BYTES);
    mlk_zeroize(k, MLKEM768_SHARED_SECRET_BYTES);
  }
  return status;
}

int mlkem768_encaps(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                    uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                    const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES])
{
  uint8_t m[MLKEM768_SEED_BYTES];
  int status;
  if (ct == NULL || k == NULL || pk == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* Checks pk before using the RNG: an invalid key returns MLKEM768_ERR_INVALID_PK
   * without consuming m.
   */
  status = check_public_key(pk);
  if (status == MLKEM768_OK)
  {
    status = mlkem768_randombytes(m, sizeof(m));
  }
  if (status == MLKEM768_OK)
  {
    status = encaps_checked(ct, k, pk, m);
  }
  if (status != MLKEM768_OK)
  {
    mlk_zeroize(ct, MLKEM768_CIPHERTEXT_BYTES);
    mlk_zeroize(k, MLKEM768_SHARED_SECRET_BYTES);
  }
  mlk_zeroize(m, sizeof(m));
  return status;
}

/* FIPS 203 Section 7.3 hash check; this does not validate the complete key pair.
 * Hashes only the pk embedded in sk and compares it with the stored H(pk); does not rerun KeyGen.
 */
static int check_secret_key(const uint8_t sk[MLKEM768_SECRET_KEY_BYTES])
{
  uint8_t digest[MLKEM768_SHARED_SECRET_BYTES];
  int status;
  mlk_hash_h(digest, sk + MLKEM768_SK_PK_OFFSET, MLKEM768_PUBLIC_KEY_BYTES);
  status = mlk_ct_memcmp(digest, sk + MLKEM768_SK_HASH_OFFSET, sizeof(digest)) == 0
             ? MLKEM768_OK : MLKEM768_ERR_INVALID_SK;
  mlk_zeroize(digest, sizeof(digest));
  return status;
}

int mlkem768_decaps(uint8_t k_prime[MLKEM768_SHARED_SECRET_BYTES],
                    const uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                    const uint8_t sk[MLKEM768_SECRET_KEY_BYTES])
{
  uint8_t message[MLKEM768_MESSAGE_BYTES];
  uint8_t input[2 * MLKEM768_SEED_BYTES], derived[2 * MLKEM768_SEED_BYTES];
  uint8_t candidate_ct[MLKEM768_CIPHERTEXT_BYTES];
  uint8_t rejection_input[MLKEM768_SEED_BYTES + MLKEM768_CIPHERTEXT_BYTES];
  uint8_t mismatch = 0;
  int status;

  if (k_prime == NULL || ct == NULL || sk == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }
  status = check_secret_key(sk);
  if (status != MLKEM768_OK)
  {
    mlk_zeroize(k_prime, MLKEM768_SHARED_SECRET_BYTES);
    return status;
  }

  /* 1. Decrypts with dkPKE in the first 1152 bytes of sk to obtain candidate m'.
   * K-PKE Decrypt does not authenticate the ciphertext or report whether m' is valid.
   */
  status = mlkem768_kpke_decrypt(message, ct, sk);
  if (status != MLKEM768_OK) goto cleanup;

  /* 2. (K_candidate, r') = G(m' || h), where h is the checked H(pk).
   * Do not return K_candidate yet; re-encryption is required to check the ciphertext.
   */
  memcpy(input, message, MLKEM768_MESSAGE_BYTES);
  memcpy(input + MLKEM768_MESSAGE_BYTES, sk + MLKEM768_SK_HASH_OFFSET, MLKEM768_SEED_BYTES);
  mlk_hash_g(derived, input, sizeof(input));

  /* 3. Always compute the replacement key K_bar = J(z || ct) and set it as the default output.
   * J is SHAKE256 with a 32-byte output. Uses the received ct, not candidate_ct.
   */
  memcpy(rejection_input, sk + MLKEM768_SK_Z_OFFSET, MLKEM768_SEED_BYTES);
  memcpy(rejection_input + MLKEM768_SEED_BYTES, ct, MLKEM768_CIPHERTEXT_BYTES);
  mlk_hash_j(k_prime, rejection_input, sizeof(rejection_input));

  /* 4. Calls K-PKE Encrypt directly to compute ct' from the embedded pk, m', and r'.
   * Does not call Encaps: no new randomness is obtained and no additional pk modulus check is made.
   */
  status = mlkem768_kpke_encrypt(candidate_ct, sk + MLKEM768_SK_PK_OFFSET,
                                message, derived + MLKEM768_SHARED_SECRET_BYTES);
  if (status != MLKEM768_OK) goto cleanup;

  /* 5. Selects K_candidate only if the entire ct matches ct'. Does not branch on
   * mismatch or expose this flag. A mismatching ciphertext still returns MLKEM768_OK.
   */
  mismatch = mlk_ct_memcmp(ct, candidate_ct, MLKEM768_CIPHERTEXT_BYTES);
  mlk_ct_cmov_zero(k_prime, derived, MLKEM768_SHARED_SECRET_BYTES, mismatch);

cleanup:
  if (status != MLKEM768_OK) mlk_zeroize(k_prime, MLKEM768_SHARED_SECRET_BYTES);
  mlk_zeroize(message, sizeof(message));
  mlk_zeroize(input, sizeof(input));
  mlk_zeroize(derived, sizeof(derived));
  mlk_zeroize(candidate_ct, sizeof(candidate_ct));
  mlk_zeroize(rejection_input, sizeof(rejection_input));
  mlk_zeroize(&mismatch, sizeof(mismatch));
  return status;
}
