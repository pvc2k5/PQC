/* Cau hinh rieng cho MCU; khong dung arena 128 KiB cua Zynq. */
#ifndef STM32_MLKEM_CONFIG_H
#define STM32_MLKEM_CONFIG_H
#include <stddef.h>
#define MLK_CONFIG_PARAMETER_SET 768
#define MLK_CONFIG_NAMESPACE_PREFIX stm32_mlkem
#define MLK_CONFIG_NO_RANDOMIZED_API
#define MLK_CONFIG_SERIAL_FIPS202_ONLY
#define MLK_CONFIG_CUSTOM_ALLOC_FREE
void *stm32_arena_alloc(size_t size);
#define MLK_CUSTOM_ALLOC(v, T, N) T *v = (T *)stm32_arena_alloc(sizeof(T) * (N))
#define MLK_CUSTOM_FREE(v, T, N) ((void)(v))
#endif
