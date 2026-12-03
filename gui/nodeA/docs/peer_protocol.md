# Peer TCP Protocol, Version 2

Node A is the TCP client and Node B is the server. One TCP connection carries exactly one ML-KEM session. A new message uses a new KeyGen session and a new TCP connection. Node B returns to `accept()` after each connection and keeps listening until explicitly stopped.

| Step | Sender | Type | Exact value fields |
| --- | --- | --- | --- |
| 1 | A | `public_key` | `public_key`: 1184 bytes as hex |
| 2 | B | `ciphertext` | `ciphertext`: 1088 bytes as hex; `fingerprint`: SHA-256 hex of B's Encaps shared secret |
| 3 | A | `aes_packet` | `packet`: version 1 AES packet object; `fingerprint`: SHA-256 hex of A's Decaps shared secret |
| 4 | B | `result` | `status`: `verified`, `rejected`, or `error`; `fingerprint`: SHA-256 hex of B's Encaps shared secret |

Each frame is a 4-byte big-endian length followed by one JSON object of at most 256 KiB. Every object contains exactly `version` (integer 2), `type`, nonzero uint32 `session_id`, and the listed value fields. The fingerprint must be exactly 64 lowercase hexadecimal characters. The session ID stays constant throughout the connection. Messages are limited to 65536 UTF-8 bytes. Each receive has a 30-second deadline, and B serves one connection at a time.

Version 1 peers are not compatible with version 2. Both sides reject unsupported versions; there is no silent downgrade or compatibility mode. Keep the JSON field set exact. Public keys, ciphertexts, AES packets, statuses, and fingerprints are the only TCP values. The 32-byte shared secret is never sent.

Each node computes its own fingerprint from its derived shared secret. B compares the A fingerprint with its Encaps fingerprint before attempting AES-GCM decryption, and rejects a mismatch even if the AES packet could authenticate. A independently compares both fingerprints and reports MATCH or MISMATCH. AES-GCM success does not replace this comparison.

Both desktop applications have an opt-in derived-key debug display. It reveals only the local 32-byte shared secret as 64 hex characters while that session is active. Debug mode is off by default. Turning it off, ending the session, disconnecting, or invalidating an event clears the display. A visible warning explains that anyone who sees a debug key can decrypt that session. Timestamped event histories retain session IDs and fingerprints, never raw keys, secret keys, or seeds.

There is no TLS or peer authentication. An active attacker can replace the public key or forge the `result` message and fingerprints. Use a trusted LAN or VPN.
