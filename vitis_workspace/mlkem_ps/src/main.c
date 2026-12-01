#include <stdint.h>
#include <string.h>
#include "board_config.h"
#include "drivers/keygen_hw.h"
#include "drivers/keygen_expected.h"
#include "xil_printf.h"

static const uint8_t diagnostic_d[32] = {
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F,
    0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F};
static const uint8_t diagnostic_z[32] = {
    0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F,
    0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F};
static uint8_t actual_pk[1184];
static uint8_t actual_sk[2400];

/**
 * @param run_number Diagnostic pass number printed with comparison results.
 * @return Zero when all bytes match or a negative result on driver or comparison failure.
 */
static int run_diagnostic(unsigned run_number)
{
    unsigned i;
    int result = keygen_hw_run(diagnostic_d, diagnostic_z, actual_pk, actual_sk,
                               KEYGEN_HW_TIMEOUT_MS);
    if (result != 0)
    {
        xil_printf("KEYGEN diagnostic %u failed rc=%d hw_error=%lu\r\n",
                   run_number, result, (unsigned long)keygen_hw_last_error_code);
        return result;
    }
    for (i = 0; i < sizeof actual_pk; ++i)
    {
        if (actual_pk[i] != expected_pk[i])
        {
            xil_printf("PK mismatch run=%u offset=%u actual=%02x expected=%02x\r\n",
                       run_number, i, actual_pk[i], expected_pk[i]);
            return -1;
        }
    }
    for (i = 0; i < sizeof actual_sk; ++i)
    {
        if (actual_sk[i] != expected_sk[i])
        {
            xil_printf("SK mismatch run=%u offset=%u actual=%02x expected=%02x\r\n",
                       run_number, i, actual_sk[i], expected_sk[i]);
            return -1;
        }
    }
    xil_printf("KEYGEN diagnostic %u PASS pk=1184 sk=2400\r\n", run_number);
    return 0;
}

int main(void)
{
    if (run_diagnostic(1U) == 0 && run_diagnostic(2U) == 0)
        xil_printf("PL KeyGen byte comparison passed twice\r\n");
    while (1)
    {
    }
}
