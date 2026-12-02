# mlkem-native integration

Upstream: https://github.com/pq-code-package/mlkem-native/releases/tag/v2.0.0
Commit: d1b2fe782888bdb761a50336012923180be7f502
Selected license: MIT; upstream LICENSE and per-file notices retained.

The project uses portable C, ML-KEM-768, namespace mlkem_native_backend, deterministic test APIs, and serial FIPS202. No assembly backend or entropy provider is enabled.

src/mlkem_backend.c is the only translation unit including the amalgamated backend. Upstream C/assembly file suffixes and corresponding includes were mechanically changed to .inc to prevent Vitis recursive source discovery from compiling duplicates. The custom configuration uses src/mlkem_workspace.h for a static aligned scratch arena. Original configuration is retained as mlkem_native_config.original.h.txt.

PROVENANCE.json records original source hashes and archive provenance. INTEGRATION_CHANGES.json records adaptation details. INTEGRATED_FILES_SHA256.json records integrated upstream file hashes. The wrappers, tests, UART integration and arena belong to the integration layer; they are not upstream cryptographic primitives.

For this project, see ../../README.md, ../../firmware/stm32_bridge/README.md and ../../VALIDATION.md for running instructions and validation evidence. The original Zynq BSP and benchmark are not part of this package. This integration is not a FIPS certification. The Python app supplies fresh OS randomness to the seeded APIs; MCU hardware RNG is not enabled.
