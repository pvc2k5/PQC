/* Cấu hình board Node B. Chỉ dùng UART1 và bộ đếm toàn cục của PS. */
#ifndef BOARD_CONFIG_H
#define BOARD_CONFIG_H

#include "xparameters.h"

/* XUartPs_LookupConfig() nhận địa chỉ gốc với BSP kiểu SDT (Vitis mới),
 * và nhận mã thiết bị với BSP kiểu cũ (Vitis 2022.2). */
#ifdef SDT
#define BOARD_UART_BASEADDR XPAR_XUARTPS_0_BASEADDR
#else
#define BOARD_UART_BASEADDR XPAR_XUARTPS_0_DEVICE_ID
#endif
#define BOARD_UART_BAUD_RATE 115200U
#define UART_TX_TIMEOUT_MS 1000U

#endif
