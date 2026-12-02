/* Project configuration for pinned mlkem-native v2.0.0, portable C. */
#ifndef WK4_NATIVE_CONFIG_H
#define WK4_NATIVE_CONFIG_H
#define MLK_CONFIG_PARAMETER_SET 768
#define MLK_CONFIG_NAMESPACE_PREFIX mlkem_native_backend
#define MLK_CONFIG_NO_RANDOMIZED_API
#define MLK_CONFIG_SERIAL_FIPS202_ONLY
#define MLK_CONFIG_CUSTOM_ALLOC_FREE
#include "../../../../src/mlkem_workspace.h"
#define MLK_CUSTOM_ALLOC(v, T, N) T *v = (T *)mlkem_workspace_alloc(sizeof(T) * (N))
#define MLK_CUSTOM_FREE(v, T, N) ((void)(v))
#endif
