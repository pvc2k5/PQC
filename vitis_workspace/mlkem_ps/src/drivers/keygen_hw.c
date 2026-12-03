#include "keygen_hw.h"
#include "board_config.h"
#include "xil_io.h"
#include "xil_types.h"
#include "xiltimer.h"
#include <string.h>

#define REG_CTRL 0x00U
#define REG_STATUS 0x04U
#define REG_ERROR_CODE 0x50U
#define REG_SEED_VALID 0x54U
#define REG_SEED_D 0x10U
#define REG_SEED_Z 0x30U
#define REG_EK 0x1000U
#define REG_DK 0x14A0U
#define CTRL_START 0x01U
#define CTRL_SOFT_RESET 0x02U
#define STATUS_BUSY 0x01U
#define STATUS_DONE 0x02U
#define STATUS_ERROR 0x04U
#define STATUS_RESULTS_VALID 0x08U

volatile uint32_t keygen_hw_last_error_code;
static uint8_t result_scratch[KEYGEN_PUBLIC_KEY_BYTES + KEYGEN_SECRET_KEY_BYTES];

/**
 * @param start Timer tick at the beginning of the wait.
 * @param timeout_ms Elapsed wall clock limit in milliseconds.
 * @return Nonzero when elapsed BSP timer ticks reach the limit.
 */
static int expired(XTime start, uint32_t timeout_ms)
{
    XTime current;
    XTime_GetTime(&current);
    return ((current - start) * 1000U / COUNTS_PER_SECOND) >= timeout_ms;
}

static uint32_t read_reg(uint32_t offset)
{
    return Xil_In32((UINTPTR)KEYGEN_HW_BASEADDR + offset);
}

static void write_reg(uint32_t offset, uint32_t value)
{
    Xil_Out32((UINTPTR)KEYGEN_HW_BASEADDR + offset, value);
}

/**
 * @param offset Start CSR offset for packed output words.
 * @param dst Destination byte buffer.
 * @param length Number of bytes to unpack. Length must be word aligned.
 */
static void unpack_result(uint32_t offset, uint8_t *dst, size_t length)
{
    size_t i;
    for (i = 0U; i < length; i += 4U)
    {
        uint32_t word = read_reg(offset + (uint32_t)i);
        dst[i] = (uint8_t)word;
        dst[i + 1U] = (uint8_t)(word >> 8);
        dst[i + 2U] = (uint8_t)(word >> 16);
        dst[i + 3U] = (uint8_t)(word >> 24);
    }
}

/**
 * @param offset Start CSR offset for seed words.
 * @param seed Seed bytes in ML-KEM order.
 */
static void pack_seed(uint32_t offset, const uint8_t seed[32])
{
    unsigned i;
    for (i = 0U; i < 8U; ++i)
    {
        uint32_t word = (uint32_t)seed[4U * i] |
                        ((uint32_t)seed[4U * i + 1U] << 8) |
                        ((uint32_t)seed[4U * i + 2U] << 16) |
                        ((uint32_t)seed[4U * i + 3U] << 24);
        write_reg(offset + 4U * i, word);
    }
}

/**
 * @param start Timer tick marking the operation deadline.
 * @param timeout_ms Maximum elapsed time in milliseconds.
 * @return Zero when idle or KEYGEN_HW_TIMEOUT when the limit expires.
 */
static int wait_for_idle(XTime start, uint32_t timeout_ms)
{
    while ((read_reg(REG_STATUS) & STATUS_BUSY) != 0U)
    {
        if (expired(start, timeout_ms))
            return KEYGEN_HW_TIMEOUT;
    }
    return 0;
}

/**
 * @param d Seed d in its original byte order.
 * @param z Seed z in its original byte order.
 * @return Zero when all sixteen seed words are accepted or KEYGEN_HW_ERROR otherwise.
 */
static int load_seeds(const uint8_t d[32], const uint8_t z[32])
{
    write_reg(REG_STATUS, STATUS_DONE | STATUS_ERROR);
    pack_seed(REG_SEED_D, d);
    pack_seed(REG_SEED_Z, z);
    return read_reg(REG_SEED_VALID) == 0xFFFFU ? 0 : KEYGEN_HW_ERROR;
}

/**
 * @param start Timer tick marking the operation deadline.
 * @param timeout_ms Maximum elapsed time in milliseconds.
 * @param final_status Receives the successful terminal STATUS value.
 * @return Zero on completion, KEYGEN_HW_TIMEOUT on deadline, or KEYGEN_HW_ERROR on PL error.
 */
static int wait_for_result(XTime start, uint32_t timeout_ms, uint32_t *final_status)
{
    while (1)
    {
        uint32_t status = read_reg(REG_STATUS);
        if ((status & STATUS_ERROR) != 0U)
        {
            keygen_hw_last_error_code = read_reg(REG_ERROR_CODE);
            return KEYGEN_HW_ERROR;
        }
        if ((status & STATUS_DONE) != 0U)
        {
            *final_status = status;
            return 0;
        }
        if (expired(start, timeout_ms))
            return KEYGEN_HW_TIMEOUT;
    }
}

/**
 * @param status Terminal STATUS value from the PL.
 * @return Zero after copying both valid CSR key regions to private scratch or KEYGEN_HW_ERROR otherwise.
 */
static int read_results(uint32_t status)
{
    if ((status & (STATUS_BUSY | STATUS_RESULTS_VALID | STATUS_ERROR)) != STATUS_RESULTS_VALID)
        return KEYGEN_HW_ERROR;
    unpack_result(REG_EK, result_scratch, KEYGEN_PUBLIC_KEY_BYTES);
    unpack_result(REG_DK, result_scratch + KEYGEN_PUBLIC_KEY_BYTES, KEYGEN_SECRET_KEY_BYTES);
    return 0;
}

/**
 * @param timeout_ms Maximum recovery reset wait in milliseconds.
 */
static void recover_after_failure(uint32_t timeout_ms)
{
    uint32_t saved_error = keygen_hw_last_error_code;
    (void)keygen_hw_reset(timeout_ms);
    keygen_hw_last_error_code = saved_error;
}

/**
 * @param timeout_ms Maximum elapsed wait in milliseconds.
 * @return Zero when reset leaves BUSY, DONE, ERROR, and RESULTS_VALID clear, or KEYGEN_HW_TIMEOUT when the deadline expires.
 */
int keygen_hw_reset(uint32_t timeout_ms)
{
    XTime start;
    XTime_GetTime(&start);
    write_reg(REG_CTRL, CTRL_SOFT_RESET);
    while ((read_reg(REG_STATUS) &
            (STATUS_BUSY | STATUS_DONE | STATUS_ERROR | STATUS_RESULTS_VALID)) != 0U)
    {
        if (expired(start, timeout_ms))
            return KEYGEN_HW_TIMEOUT;
    }
    keygen_hw_last_error_code = 0U;
    return 0;
}

/**
 * @param d Input seed d with 32 bytes.
 * @param z Input seed z with 32 bytes.
 * @param pk Output buffer with capacity for 1184 public key bytes.
 * @param sk Output buffer with capacity for 2400 secret key bytes.
 * @param timeout_ms Elapsed wall clock limit in milliseconds.
 * @return Zero on complete output, KEYGEN_HW_TIMEOUT on deadline expiry, KEYGEN_HW_ERROR on PL failure, or KEYGEN_HW_INVALID_ARGUMENT for a null buffer. Non-null output buffers are zero on failure.
 */
int keygen_hw_run(const uint8_t d[32], const uint8_t z[32], uint8_t pk[1184],
                  uint8_t sk[2400], uint32_t timeout_ms)
{
    XTime start;
    uint32_t status = 0U;
    int result;

    if (pk != 0)
        memset(pk, 0, KEYGEN_PUBLIC_KEY_BYTES);
    if (sk != 0)
        memset(sk, 0, KEYGEN_SECRET_KEY_BYTES);
    if (pk == 0 || sk == 0 || d == 0 || z == 0)
        return KEYGEN_HW_INVALID_ARGUMENT;

    memset(result_scratch, 0, sizeof result_scratch);
    keygen_hw_last_error_code = 0U;
    XTime_GetTime(&start);
    result = wait_for_idle(start, timeout_ms);
    if (result != 0)
        goto fail;
    /* The PL requires cleared completion flags and all sixteen seed words before START. */
    result = load_seeds(d, z);
    if (result != 0)
        goto fail;
    write_reg(REG_CTRL, CTRL_START);

    /* Read output CSRs only after DONE and RESULTS_VALID agree with a clean status. */
    result = wait_for_result(start, timeout_ms, &status);
    if (result != 0)
        goto fail;
    result = read_results(status);
    if (result != 0)
        goto fail;

    memcpy(pk, result_scratch, KEYGEN_PUBLIC_KEY_BYTES);
    memcpy(sk, result_scratch + KEYGEN_PUBLIC_KEY_BYTES, KEYGEN_SECRET_KEY_BYTES);
    memset(result_scratch, 0, sizeof result_scratch);
    return 0;

fail:
    memset(result_scratch, 0, sizeof result_scratch);
    memset(pk, 0, KEYGEN_PUBLIC_KEY_BYTES);
    memset(sk, 0, KEYGEN_SECRET_KEY_BYTES);
    recover_after_failure(timeout_ms);
    return result;
}
