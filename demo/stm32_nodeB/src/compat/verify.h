/* firmware_loop.c chỉ cần mlk_zeroize, ánh xạ sang hàm xóa của bản STM32. */
#ifndef STM32_NODEB_VERIFY_H
#define STM32_NODEB_VERIFY_H
#include "stm32_support.h"
#define mlk_zeroize(buffer, length) bridge_wipe((buffer), (length))
#endif
