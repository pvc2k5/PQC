/* Node B board settings. Only PS UART1 and the global timer are used. */
#ifndef BOARD_CONFIG_H
#define BOARD_CONFIG_H

#include "xparameters.h"

/* XUartPs_LookupConfig() takes a base address with SDT-based BSPs (new Vitis)
 * and a device ID with classic BSPs (Vitis 2022.2). */
#ifdef SDT
#define BOARD_UART_BASEADDR XPAR_XUARTPS_0_BASEADDR
#else
#define BOARD_UART_BASEADDR XPAR_XUARTPS_0_DEVICE_ID
#endif
#define BOARD_UART_BAUD_RATE 115200U
#define UART_TX_TIMEOUT_MS 1000U

#endif
