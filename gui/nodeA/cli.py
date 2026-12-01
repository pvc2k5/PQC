"""Command line access to Node A board PING and KEYGEN operations."""
import argparse
from pathlib import Path
import secrets
import sys

from board_client import BoardClient, BoardError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Control the Node A ML-KEM board")
    parser.add_argument("--port", required=True, help="UART serial port")
    parser.add_argument("--baudrate", type=int, default=115200,
                        help="UART speed in bits per second")
    parser.add_argument("--timeout", type=float, default=5.0,
                        help="Per-request deadline in seconds")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping", help="Check firmware protocol version")
    keygen = commands.add_parser("keygen", help="Generate and export a public key")
    keygen.add_argument("--public-key-out", required=True,
                        help="Path for the 1184-byte public key")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one CLI command and return its process status.

    Args:
        argv: Optional argument list. When omitted, command-line arguments are used.

    Returns:
        Zero for success and one for a board or file error.
    """
    args = _parser().parse_args(argv)
    client = None
    try:
        client = BoardClient(args.port, args.baudrate, args.timeout)
        if args.command == "ping":
            # PING is a UART/firmware liveness check only: skip RESET_SESSION,
            # which also resets the PL accelerator over AXI.
            client.connect(reset_session=False)
            print(f"Board protocol version {client.ping()}")
        else:
            client.connect()
            seeds = secrets.token_bytes(64)
            result = client.keygen(seeds)
            if len(result.public_key) != 1184:
                raise BoardError("board returned an invalid public-key size")
            destination = Path(args.public_key_out)
            destination.write_bytes(result.public_key)
            print(f"KeyGen succeeded for session {result.session_id}")
            print(f"Wrote {len(result.public_key)} public-key bytes to {destination}")
    except (BoardError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
