/* K-PKE.KeyGen/Encrypt/Decrypt for ML-KEM-768 - FIPS 203, Algorithms 13-15.
 * The orchestration is implemented here; mathematical primitives use the pinned backend.
 * Specification: https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.203.pdf
 */
#include <string.h>
#include "kpke.h"
#include "poly_k.h"
#include "sampling.h"
#include "symmetric.h"
#include "verify.h"

#if MLK_CONFIG_PARAMETER_SET != 768 || MLKEM_K != MLKEM768_K || \
    MLKEM_ETA1 != 2 || MLKEM_ETA2 != 2 || MLKEM_N != MLKEM768_N || MLKEM_Q != MLKEM768_Q || \
    MLKEM_POLYVECCOMPRESSEDBYTES_DU != MLKEM768_CIPHERTEXT_U_BYTES || \
    MLKEM_POLYCOMPRESSEDBYTES_DV != MLKEM768_CIPHERTEXT_V_BYTES
#error Cau hinh backend phai trung voi ML-KEM-768 cua project.
#endif
#if defined(MLK_CONFIG_USE_NATIVE_BACKEND_ARITH) || \
    defined(MLK_CONFIG_USE_NATIVE_BACKEND_FIPS202)
#error Buoc nay chi su dung backend C, khong bat backend native.
#endif

/* A_hat[i][j] = SampleNTT(rho || j || i).
 * When transposed=1, generates A_hat^T[i][j] using rho || i || j for Encrypt.
 * SampleNTT produces values in the NTT domain; do not apply NTT to A_hat again.
 * Generates elements individually instead of x4 so row/column order is easy to compare
 * with the specification.
 */
static void generate_matrix(mlk_polymat *matrix, const uint8_t rho[MLKEM768_SEED_BYTES],
                            int transposed)
{
  uint8_t input[MLKEM768_SEED_BYTES + 2];
  memcpy(input, rho, MLKEM768_SEED_BYTES);
  for (unsigned row = 0; row < MLKEM768_K; row++)
  {
    for (unsigned col = 0; col < MLKEM768_K; col++)
    {
      input[MLKEM768_SEED_BYTES] = (uint8_t)(transposed ? row : col);
      input[MLKEM768_SEED_BYTES + 1] = (uint8_t)(transposed ? col : row);
      mlk_poly_rej_uniform(&matrix->vec[row].vec[col], input);
    }
  }
  mlk_zeroize(input, sizeof(input));
}

/* For eta1=eta2=2, PRF generates 128 bytes from seed || nonce, then CBD2 produces 256 coefficients.
 * The seed is sigma in KeyGen or r (coins) in Encrypt.
 * Noise coefficients are in [-2, 2]. The backend supplies SHAKE256 and CBD2.
 */
static void sample_noise(mlk_poly *noise, const uint8_t sigma[MLKEM768_SEED_BYTES], uint8_t nonce)
{
  uint8_t input[MLKEM768_SEED_BYTES + 1];
  uint8_t bytes[MLKEM768_ETA1 * MLKEM768_N / 4];
  memcpy(input, sigma, MLKEM768_SEED_BYTES);
  input[MLKEM768_SEED_BYTES] = nonce;
  mlk_shake256(bytes, sizeof(bytes), input, sizeof(input));
  mlk_poly_cbd2(noise, bytes);
  mlk_zeroize(bytes, sizeof(bytes));
  mlk_zeroize(input, sizeof(input));
}

int mlkem768_kpke_keygen(uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                         uint8_t sk_pke[MLKEM768_PKE_SECRET_KEY_BYTES],
                         const uint8_t d[MLKEM768_SEED_BYTES])
{
  uint8_t input[MLKEM768_SEED_BYTES + 1];
  uint8_t expanded[2 * MLKEM768_SEED_BYTES];
  mlk_polymat matrix;
  mlk_polyvec secret, error, public;
  mlk_polyvec_mulcache secret_cache;

  if (pk == NULL || sk_pke == NULL || d == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* 1. G(d || k) = rho || sigma; k=3 must be appended as exactly one byte.
   * rho is the public matrix seed; sigma is the secret seed used to sample noise.
   */
  memcpy(input, d, MLKEM768_SEED_BYTES);
  input[MLKEM768_SEED_BYTES] = (uint8_t)MLKEM768_K;
  mlk_hash_g(expanded, input, sizeof(input));

  /* 2. Generates A_hat from rho, preserving the C backend's bit-reversed order. */
  generate_matrix(&matrix, expanded, 0);

  /* 3. Nonces are consecutive: s uses 0,1,2; e uses 3,4,5.
   * Do not reuse a nonce for two polynomials sampled from the same sigma.
   */
  for (unsigned i = 0; i < MLKEM768_K; i++)
  {
    sample_noise(&secret.vec[i], expanded + MLKEM768_SEED_BYTES, (uint8_t)i);
  }
  for (unsigned i = 0; i < MLKEM768_K; i++)
  {
    sample_noise(&error.vec[i], expanded + MLKEM768_SEED_BYTES,
                 (uint8_t)(MLKEM768_K + i));
  }

  /* 4. Transforms s and e to the NTT domain; A_hat is already in this domain. */
  mlk_polyvec_ntt(&secret);
  mlk_polyvec_ntt(&error);

  /* 5. t_hat = A_hat * s_hat + e_hat.
   * Backend multiplication includes the Montgomery factor R^-1; tomont compensates
   * for it before adding e_hat. KeyGen does not need INTT because the keys are stored
   * in the NTT domain.
   */
  mlk_polyvec_mulcache_compute(&secret_cache, &secret);
  for (unsigned row = 0; row < MLKEM768_K; row++)
  {
    mlk_polyvec_basemul_acc_montgomery_cached(&public.vec[row], &matrix.vec[row],
                                             &secret, &secret_cache);
  }
  mlk_polyvec_tomont(&public);
  mlk_polyvec_add(&public, &error);

  /* 6. Reduces to [0,q) before ByteEncode12 to avoid encoding negative coefficients. */
  mlk_polyvec_reduce(&public);
  mlk_polyvec_reduce(&secret);
  mlk_polyvec_tobytes(pk, &public);
  memcpy(pk + MLKEM768_PKE_SECRET_KEY_BYTES, expanded, MLKEM768_SEED_BYTES);
  mlk_polyvec_tobytes(sk_pke, &secret);

  /* 7. Clears intermediate seeds and polynomials; output data remains owned by the caller. */
  mlk_zeroize(input, sizeof(input));
  mlk_zeroize(expanded, sizeof(expanded));
  mlk_zeroize(&secret, sizeof(secret));
  mlk_zeroize(&error, sizeof(error));
  mlk_zeroize(&secret_cache, sizeof(secret_cache));
  mlk_zeroize(&matrix, sizeof(matrix));
  mlk_zeroize(&public, sizeof(public));
  return MLKEM768_OK;
}

int mlkem768_kpke_encrypt(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                          const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                          const uint8_t message[MLKEM768_MESSAGE_BYTES],
                          const uint8_t coins[MLKEM768_SEED_BYTES])
{
  mlk_polymat transposed_matrix;
  mlk_polyvec public_key, ephemeral, error_vector, u;
  mlk_polyvec_mulcache ephemeral_cache;
  mlk_poly v, message_poly, error_scalar;

  if (ct == NULL || pk == NULL || message == NULL || coins == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* 1. Reads t_hat from the first 1152 bytes of pk; rho is in the final 32 bytes.
   * Encaps checks that pk coefficients are in [0,q) before calling this function.
   * Decaps re-encrypts with its embedded pk after the secret-key hash check,
   * without an additional pk modulus check.
   */
  mlk_polyvec_frombytes(&public_key, pk);
  generate_matrix(&transposed_matrix, pk + MLKEM768_PKE_SECRET_KEY_BYTES, 1);
  mlk_poly_frommsg(&message_poly, message);

  /* 2. Samples from coins r: y uses nonces 0..2, e1 uses 3..5, and e2 uses 6.
   * Uses the same CBD2 helper because eta1 and eta2 are both 2 in ML-KEM-768.
   */
  for (unsigned i = 0; i < MLKEM768_K; i++)
  {
    sample_noise(&ephemeral.vec[i], coins, (uint8_t)i);
  }
  for (unsigned i = 0; i < MLKEM768_K; i++)
  {
    sample_noise(&error_vector.vec[i], coins, (uint8_t)(MLKEM768_K + i));
  }
  sample_noise(&error_scalar, coins, (uint8_t)(2 * MLKEM768_K));

  /* 3. Multiplies in the NTT domain: u_hat = A_hat^T * y_hat, v_hat = t_hat^T * y_hat.
   * The cache is associated with the second operand y_hat, not t_hat or a matrix row.
   */
  mlk_polyvec_ntt(&ephemeral);
  mlk_polyvec_mulcache_compute(&ephemeral_cache, &ephemeral);
  for (unsigned row = 0; row < MLKEM768_K; row++)
  {
    mlk_polyvec_basemul_acc_montgomery_cached(&u.vec[row], &transposed_matrix.vec[row],
                                             &ephemeral, &ephemeral_cache);
  }
  mlk_polyvec_basemul_acc_montgomery_cached(&v, &public_key, &ephemeral, &ephemeral_cache);

  /* 4. Returns to the coefficient domain, then adds noise and the message.
   * The backend invntt_tomont compensates for the multiplication factor R^-1;
   * do not apply tomont again. Encrypt needs INTT because ciphertext compresses
   * u/v in the coefficient domain, whereas KeyGen stores keys in the NTT domain.
   */
  mlk_polyvec_invntt_tomont(&u);
  mlk_poly_invntt_tomont(&v);
  mlk_polyvec_add(&u, &error_vector);
  mlk_poly_add(&v, &error_scalar);
  mlk_poly_add(&v, &message_poly);

  /* 5. Reduces, then compresses: c1 (u, du=10) occupies 960 bytes;
   * c2 (v, dv=4) occupies 128 bytes.
   */
  mlk_polyvec_reduce(&u);
  mlk_poly_reduce(&v);
  mlk_polyvec_compress_du(ct, &u);
  mlk_poly_compress_dv(ct + MLKEM768_CIPHERTEXT_U_BYTES, &v);

  /* 6. Clears intermediate data; does not modify the caller's message, coins, or pk. */
  mlk_zeroize(&ephemeral, sizeof(ephemeral));
  mlk_zeroize(&ephemeral_cache, sizeof(ephemeral_cache));
  mlk_zeroize(&error_vector, sizeof(error_vector));
  mlk_zeroize(&error_scalar, sizeof(error_scalar));
  mlk_zeroize(&message_poly, sizeof(message_poly));
  mlk_zeroize(&u, sizeof(u));
  mlk_zeroize(&v, sizeof(v));
  mlk_zeroize(&public_key, sizeof(public_key));
  mlk_zeroize(&transposed_matrix, sizeof(transposed_matrix));
  return MLKEM768_OK;
}

int mlkem768_kpke_decrypt(uint8_t message[MLKEM768_MESSAGE_BYTES],
                          const uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                          const uint8_t sk_pke[MLKEM768_PKE_SECRET_KEY_BYTES])
{
  mlk_polyvec u, secret;
  mlk_polyvec_mulcache u_cache;
  mlk_poly v, product;

  if (message == NULL || ct == NULL || sk_pke == NULL)
  {
    return MLKEM768_ERR_INVALID_ARGUMENT;
  }

  /* 1. Reads u/v from the two ciphertext segments: c1 is 960 bytes and c2 is 128 bytes.
   * Decompress returns values in the coefficient domain, unlike s_hat in the secret key.
   */
  mlk_polyvec_decompress_du(&u, ct);
  mlk_poly_decompress_dv(&v, ct + MLKEM768_CIPHERTEXT_U_BYTES);
  mlk_polyvec_frombytes(&secret, sk_pke);

  /* 2. product = INTT(s_hat^T * NTT(u)).
   * Only u is transformed with NTT; KeyGen stored s_hat in the NTT domain.
   * The cache is associated with the second operand u_hat, not s_hat.
   */
  mlk_polyvec_ntt(&u);
  mlk_polyvec_mulcache_compute(&u_cache, &u);
  mlk_polyvec_basemul_acc_montgomery_cached(&product, &secret, &u, &u_cache);
  mlk_poly_invntt_tomont(&product);

  /* 3. Recovers the message from v - product using Compress1/ByteEncode1 via the backend primitive.
   * invntt_tomont has compensated for the Montgomery scale from multiplication;
   * do not apply tomont again.
   */
  mlk_poly_sub(&v, &product);
  mlk_poly_reduce(&v);
  mlk_poly_tomsg(message, &v);

  /* 4. Clears the working buffers and leaves the caller's ciphertext/sk unchanged. */
  mlk_zeroize(&u, sizeof(u));
  mlk_zeroize(&secret, sizeof(secret));
  mlk_zeroize(&u_cache, sizeof(u_cache));
  mlk_zeroize(&v, sizeof(v));
  mlk_zeroize(&product, sizeof(product));
  return MLKEM768_OK;
}
