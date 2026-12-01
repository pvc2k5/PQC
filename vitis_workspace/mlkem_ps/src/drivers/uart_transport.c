#include "uart_transport.h"
#include "board_config.h"
#include "xil_types.h"
#include "xstatus.h"
#include "xiltimer.h"
#include "xuartps.h"
#include "xuartps_hw.h"
#include "xil_io.h"
#include <limits.h>
#include <stdint.h>

static XUartPs uart;
static int initialized;

/** @param start Timer tick at the beginning of the wait. @param timeout_ms Elapsed limit in milliseconds. @return Nonzero when expired. */
static int expired(XTime start, uint32_t timeout_ms)
{
    XTime current;
    XTime_GetTime(&current);
    return ((current - start) * 1000U / COUNTS_PER_SECOND) >= timeout_ms;
}

int uart_transport_init(void)
{
    XUartPs_Config *config = XUartPs_LookupConfig((UINTPTR)BOARD_UART_BASEADDR);
    initialized = 0;
    if (config == 0 || XUartPs_CfgInitialize(&uart, config, config->BaseAddress) != XST_SUCCESS)
        return UART_TRANSPORT_ERROR;
    XUartPs_SetOperMode(&uart, XUARTPS_OPER_MODE_NORMAL);
    XUartPs_SetOptions(&uart, 0U);
    if (XUartPs_SetBaudRate(&uart, BOARD_UART_BAUD_RATE) != XST_SUCCESS)
        return UART_TRANSPORT_ERROR;
    Xil_Out32(uart.Config.BaseAddress + XUARTPS_IDR_OFFSET, XUARTPS_IXR_MASK);
    Xil_Out32(uart.Config.BaseAddress + XUARTPS_ISR_OFFSET, XUARTPS_IXR_MASK);
    initialized = 1;
    return 0;
}

int uart_transport_read(uint8_t *dst, size_t capacity)
{
    u32 received;
    if (!initialized)
        return UART_TRANSPORT_NOT_INITIALIZED;
    if ((dst == 0 && capacity != 0U) || capacity > (size_t)INT_MAX)
        return UART_TRANSPORT_ERROR;
    if (capacity == 0U)
        return 0;
    {
        u32 errors = Xil_In32(uart.Config.BaseAddress + XUARTPS_ISR_OFFSET) &
                     (XUARTPS_IXR_OVER | XUARTPS_IXR_FRAMING | XUARTPS_IXR_PARITY);
        if (errors != 0U)
        {
            Xil_Out32(uart.Config.BaseAddress + XUARTPS_ISR_OFFSET, errors);
            return UART_TRANSPORT_ERROR;
        }
    }
    received = XUartPs_Recv(&uart, dst, (u32)capacity);
    return received <= (u32)INT_MAX ? (int)received : UART_TRANSPORT_ERROR;
}

int uart_transport_write(const uint8_t *src, size_t length, uint32_t timeout_ms)
{
    size_t sent = 0U;
    XTime start;
    if (!initialized)
        return UART_TRANSPORT_NOT_INITIALIZED;
    if ((src == 0 && length != 0U) || length > UINT32_MAX)
        return UART_TRANSPORT_ERROR;
    if (length == 0U)
        return 0;
    XTime_GetTime(&start);
    while (sent < length)
    {
        u32 count;
        if (expired(start, timeout_ms))
            return UART_TRANSPORT_TIMEOUT;
        count = XUartPs_Send(&uart, (u8 *)(src + sent), (u32)(length - sent));
        if (count > 0U)
            sent += count;
    }
    while (XUartPs_IsSending(&uart) != 0U)
    {
        if (expired(start, timeout_ms))
            return UART_TRANSPORT_TIMEOUT;
    }
    return 0;
}
