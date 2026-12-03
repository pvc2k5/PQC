/* Nối hàm Encaps mà encaps_handler.c gọi với mlkem-native và vùng nhớ của STM32. */
#include <string.h>
#include "stm32_support.h"
#include "mlkem768_internal.h"
#include "../third_party/mlkem-native/mlkem/mlkem_native.h"

int mlkem768_encaps_internal(uint8_t ct[MLKEM768_CIPHERTEXT_BYTES],
                             uint8_t k[MLKEM768_SHARED_SECRET_BYTES],
                             const uint8_t pk[MLKEM768_PUBLIC_KEY_BYTES],
                             const uint8_t m[MLKEM768_SEED_BYTES])
{
    int status;
    if (ct == NULL || k == NULL || pk == NULL || m == NULL) { return MLKEM768_ERR_INVALID_ARGUMENT; }
    stm32_arena_reset();
    status = stm32_mlkem_enc_derand(ct, k, pk, m);
    stm32_arena_reset();
    if (status == 0) { return MLKEM768_OK; }
    bridge_wipe(ct, MLKEM768_CIPHERTEXT_BYTES);
    bridge_wipe(k, MLKEM768_SHARED_SECRET_BYTES);
    return status == MLK_ERR_INVALID_PK ? MLKEM768_ERR_INVALID_PK : MLKEM768_ERR_INVALID_ARGUMENT;
}
