cmake_minimum_required(VERSION 3.16)
project(reference_encaps C)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

if(NOT CMAKE_CONFIGURATION_TYPES AND NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# The PQC root holds the shared ML-KEM library and the fail-closed RNG provider.
get_filename_component(PQC_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../.." ABSOLUTE)
set(MLKEM_DIR "${PQC_ROOT}/sw/mlkem")
set(VENDOR_DIR "${MLKEM_DIR}/third_party/mlkem-native")
set(VENDOR_SRC_DIR "${VENDOR_DIR}/mlkem/src")

add_executable(reference_encaps
  reference_encaps.c
  "${PQC_ROOT}/vitis_workspace/mlkem_ps/src/app/rng_disabled.c"
  "${MLKEM_DIR}/src/kem.c"
  "${MLKEM_DIR}/src/kpke.c"
  "${VENDOR_SRC_DIR}/compress.c"
  "${VENDOR_SRC_DIR}/debug.c"
  "${VENDOR_SRC_DIR}/poly.c"
  "${VENDOR_SRC_DIR}/poly_k.c"
  "${VENDOR_SRC_DIR}/sampling.c"
  "${VENDOR_SRC_DIR}/verify.c"
  "${VENDOR_SRC_DIR}/fips202/fips202.c"
  "${VENDOR_SRC_DIR}/fips202/fips202x4.c"
  "${VENDOR_SRC_DIR}/fips202/keccakf1600.c"
)

target_compile_definitions(reference_encaps PRIVATE
  MLK_CONFIG_PARAMETER_SET=768
  MLK_CONFIG_NAMESPACE_PREFIX=mlkem768_backend
)

target_include_directories(reference_encaps PRIVATE
  "${MLKEM_DIR}/include"
  "${MLKEM_DIR}/src"
  "${VENDOR_DIR}/mlkem"
  "${VENDOR_SRC_DIR}"
)

if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(reference_encaps PRIVATE -Wall -Wextra -Werror)
elseif(CMAKE_C_COMPILER_ID STREQUAL "MSVC")
  target_compile_options(reference_encaps PRIVATE /W3)
endif()
