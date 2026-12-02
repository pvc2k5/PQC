"""Command line access to Node A board PING, KEYGEN, and round-trip operations."""
import argparse
import math
from pathlib import Path
import secrets
import sys

from board_client import (
    PUBLIC_KEY_SIZE,
    SEED_SIZE,
    BoardClient,
    BoardError,
)
from roundtrip import (
    DEFAULT_TOOL_TIMEOUT_S,
    RoundtripError,
    RepeatedRoundtripError,
    run_repeated_roundtrips,
)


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
    roundtrip = commands.add_parser(
        "roundtrip",
        help="Check board decapsulation against the reference Encaps tool")
    roundtrip.add_argument("--reference-tool", required=True,
                           help="Path to the reference_encaps executable")
    roundtrip.add_argument("--modify-ciphertext", action="store_true",
                           help="Flip one ciphertext bit and expect the "
                                "implicit-rejection key")
    roundtrip.add_argument("--work-dir", default=None,
                           help="Directory that keeps pk.bin, m.bin, ct.bin, "
                                "and expected_key.bin")
    roundtrip.add_argument("--tool-timeout", type=float,
                           default=DEFAULT_TOOL_TIMEOUT_S,
                           help="Reference tool deadline in seconds")
    roundtrip.add_argument("--rounds", type=int, default=1,
                           help="Consecutive complete rounds (use 100 for the board repeatability run)")
    return parser


def _run_ping(client: BoardClient) -> None:
    """Verify protocol version 1 without resetting the PL accelerator.

    Args:
        client: Client whose connection is opened and closed by the caller.

    Raises:
        BoardError: If the board does not answer PING correctly.
    """
    # PING is a UART/firmware liveness check only: skip RESET_SESSION,
    # which also resets the PL accelerator over AXI.
    client.connect(reset_session=False)
    print(f"Board protocol version {client.ping()}")


def _run_keygen(client: BoardClient, public_key_out: str) -> None:
    """Generate a key pair on the board and write its public key to a file.

    Args:
        client: Client whose connection is opened and closed by the caller.
        public_key_out: Destination path that receives exactly 1184 bytes.

    Raises:
        BoardError: If KEYGEN fails or the returned public key has the wrong size.
        OSError: If the public key file cannot be written.
    """
    client.connect()
    seeds = secrets.token_bytes(SEED_SIZE)
    result = client.keygen(seeds)
    if len(result.public_key) != PUBLIC_KEY_SIZE:
        raise BoardError("board returned an invalid public-key size")
    destination = Path(public_key_out)
    destination.write_bytes(result.public_key)
    print(f"KeyGen succeeded for session {result.session_id}")
    print(f"Wrote {len(result.public_key)} public-key bytes to {destination}")


def _validate_roundtrip_args(args: argparse.Namespace) -> None:
    """Check the reference tool and deadline before any port is opened.

    Args:
        args: Parsed roundtrip options with a reference tool path and a
            tool deadline in seconds.

    Raises:
        RoundtripError: If the tool is not a file or the deadline is not a
            finite positive number.
    """
    tool = Path(args.reference_tool)
    if not tool.is_file():
        raise RoundtripError(f"reference tool not found: {tool}")
    if not math.isfinite(args.tool_timeout) or args.tool_timeout <= 0:
        raise RoundtripError("--tool-timeout must be finite and positive")
    if isinstance(args.rounds, bool) or not isinstance(args.rounds, int) or args.rounds <= 0:
        raise RoundtripError("--rounds must be a positive integer")


def _print_repeat_result(result) -> None:
    """Print non-secret per-round measurements and an aggregate summary.

    Args:
        result: Repeated-round summary containing no key bytes.
    """
    for sample in result.samples:
        comparison = "MATCH" if sample.matched else "MISMATCH"
        print(f"Round {sample.round_index}/{result.requested_rounds}: "
              f"session={sample.session_id}, {comparison}, "
              f"host_roundtrip_seconds={sample.host_duration_s:.6f}, "
              "pl_keygen_cycles=unavailable")
    print(f"Completed rounds: {result.completed_rounds}/{result.requested_rounds}; "
          f"mismatches={result.mismatch_count}; "
          f"host_roundtrip_total_seconds={result.total_host_duration_s:.6f}")
    if result.samples:
        print(f"PL cycle telemetry unavailable: {result.samples[0].cycle_count_reason}")


def _run_roundtrip(client: BoardClient, args: argparse.Namespace) -> None:
    """Run consecutive reference-encapsulation round trips on one connection.

    Key bytes are never printed.

    Args:
        client: Client whose connection is opened and closed by the caller.
        args: Parsed and validated roundtrip options, including the tool path,
            the ciphertext modification flag, the optional work directory, and
            the tool deadline in seconds.

    Raises:
        RoundtripError: If any completed round mismatches or a round fails.
        BoardError: If the board request fails.
    """
    work_dir = Path(args.work_dir) if args.work_dir else None
    client.connect()
    try:
        result = run_repeated_roundtrips(
            client, [args.reference_tool], rounds=args.rounds,
            modify=args.modify_ciphertext, work_dir=work_dir,
            tool_timeout_s=args.tool_timeout)
    except RepeatedRoundtripError as exc:
        _print_repeat_result(exc.result)
        raise
    _print_repeat_result(result)
    if result.mismatch_count:
        raise RoundtripError(
            f"{result.mismatch_count} shared-secret mismatch(es) across "
            f"{result.completed_rounds} completed round(s)")


def main(argv: list[str] | None = None) -> int:
    """Run one CLI command and return its process status.

    Args:
        argv: Optional argument list. When omitted, command-line arguments are used.

    Returns:
        Zero for success and one for a board, file, or round-trip error.
    """
    args = _parser().parse_args(argv)
    client = None
    try:
        if args.command == "roundtrip":
            _validate_roundtrip_args(args)
        client = BoardClient(args.port, args.baudrate, args.timeout)
        if args.command == "ping":
            _run_ping(client)
        elif args.command == "keygen":
            _run_keygen(client, args.public_key_out)
        else:
            _run_roundtrip(client, args)
    except (BoardError, RoundtripError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
