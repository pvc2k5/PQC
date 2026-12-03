# Peer TCP Protocol, Version 1

Node A is the TCP client and Node B is the server. One connection carries one session, in this order:

| Step | Sender | Type | Value field |
| --- | --- | --- | --- |
| 1 | A | `public_key` | `public_key`, 1184 bytes as hex |
| 2 | B | `ciphertext` | `ciphertext`, 1088 bytes as hex |
| 3 | A | `aes_packet` | `packet`, the version 1 AES packet object |
| 4 | B | `result` | `status`: `verified`, `rejected`, or `error` |

Every frame is a 4-byte big-endian length followed by one JSON object of at most 256 KiB. The object contains exactly `version` (1), `type`, `session_id` (nonzero uint32) and the value field. The session ID must stay the same for the whole connection. Messages are limited to 65536 UTF-8 bytes. Each receive has a 30-second deadline, and B serves one connection at a time.

The shared secret is the AES-256-GCM key on both sides and is never sent over TCP. B reports `verified` only after the GCM tag and UTF-8 decoding succeed, and `rejected` otherwise.

There is no TLS or peer authentication. An active attacker can replace the public key or forge the `result` message. Use a trusted LAN or VPN.
