# Reused Source Code

- Upstream: https://github.com/pq-code-package/mlkem-native
- Commit: `d1b2fe782888bdb761a50336012923180be7f502`.
- Only the files inventoried in step 1 were imported, with their upstream contents unchanged.
- The LICENSE file and each file's SPDX identifiers are preserved. The library
  code and RNG have separate licensing terms, as described in LICENSE.
- The files `test/notrandombytes/notrandombytes.c` and
  `test/notrandombytes/notrandombytes.h` were moved to `test_only_rng/` without
  changing their contents. This RNG is intended for learning and testing only.
- `kem.c`, `indcpa.c`, the amalgamated build, and native assembly backends were
  not imported.
- `SHA256SUMS` contains checksums for all 29 files imported from upstream.

Verify the checksums from this directory:

```bash
sha256sum -c SHA256SUMS
```

The build at the project root uses parameter set 768 and the
`mlkem768_backend` namespace, with native arithmetic and FIPS202 backends
disabled. The upstream compiler barrier and zeroization mechanisms are preserved.
