#include <stddef.h>
#include <stdint.h>

#include "mlkem768.h"
#include "mlkem768_internal.h"

/**
 * @param out Output buffer to clear. NULL is rejected.
 * @param outlen Number of output bytes available for clearing.
 * @return MLKEM768_ERR_RNG after clearing a non-NULL buffer or
 *         MLKEM768_ERR_INVALID_ARGUMENT when out is NULL.
 */
int mlkem768_randombytes(uint8_t *out, size_t outlen)
{
    volatile uint8_t *bytes = out;
    size_t i;

    if (out == NULL)
        return MLKEM768_ERR_INVALID_ARGUMENT;
    for (i = 0U; i < outlen; ++i)
        bytes[i] = 0U;
    return MLKEM768_ERR_RNG;
}
