"""Reference ML-KEM encapsulation checked against board decapsulation.

Input shape errors raise ValueError. Failures of the reference tool, file
handling, or board output shape raise RoundtripError. Board failures raised
by the client, such as BoardError, propagate unchanged.
"""
from dataclasses import dataclass
import hashlib
import hmac
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from typing import Callable, Sequence

from board_client import (
    CIPHERTEXT_SIZE,
    PUBLIC_KEY_SIZE,
    SEED_SIZE,
    SHARED_SECRET_SIZE,
    BoardError,
)

MESSAGE_SIZE = 32
Z_OFFSET = 32
Z_SIZE = 32
DEFAULT_TOOL_TIMEOUT_S = 30.0
MODIFIED_BYTE_INDEX = 17
MODIFIED_BIT_MASK = 0x80
PL_CYCLE_COUNT_UNAVAILABLE_REASON = (
    "version 1 UART responses do not expose the PL CYCLE_COUNT register at +0x08")


class RoundtripError(Exception):
    """Reference tool, file, or board output failure during a round trip."""


@dataclass(frozen=True)
class RoundtripMeasurement:
    """One successful host round-trip attempt with separate cycle telemetry.

    Args:
        round_index: One-based position in the repeated run.
        session_id: Board session used for this attempt.
        matched: True if the board shared secret matched the reference output.
        host_duration_s: Wall-clock time for one complete host round trip.
        pl_cycle_count: PL KeyGen cycle count when board telemetry is available.
        cycle_count_reason: Explanation when the PL cycle count is unavailable.
    """

    round_index: int
    session_id: int
    matched: bool
    host_duration_s: float
    pl_cycle_count: int | None
    cycle_count_reason: str | None


@dataclass(frozen=True)
class RepeatedRoundtripResult:
    """Measurements completed before a repeated run returned or stopped.

    Args:
        requested_rounds: Number of rounds requested by the caller.
        samples: Completed attempts, containing no key material.
    """

    requested_rounds: int
    samples: tuple[RoundtripMeasurement, ...]

    @property
    def completed_rounds(self) -> int:
        """Return the number of attempts that reached a Decaps result."""
        return len(self.samples)

    @property
    def mismatch_count(self) -> int:
        """Return the number of completed rounds with unequal shared secrets."""
        return sum(not sample.matched for sample in self.samples)

    @property
    def total_host_duration_s(self) -> float:
        """Return the sum of measured per-round host durations in seconds."""
        return sum(sample.host_duration_s for sample in self.samples)


class RepeatedRoundtripError(RoundtripError):
    """A board or reference-tool failure that stopped a repeated run."""

    def __init__(self, message: str, result: RepeatedRoundtripResult):
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class RoundtripResult:
    """Outcome of one round trip. Key material is intentionally not stored.

    Args:
        session_id: Board-issued session identifier used for DECAPS.
        modified_ciphertext: True when one ciphertext bit was flipped first.
        matched: True when the board key equals the expected key.
    """

    session_id: int
    modified_ciphertext: bool
    matched: bool


def run_repeated_roundtrips(
        client, tool_command: Sequence[str], *, rounds: int = 100,
        modify: bool = False,
        seed_provider: Callable[[int], bytes] = secrets.token_bytes,
        work_dir: Path | None = None,
        tool_timeout_s: float = DEFAULT_TOOL_TIMEOUT_S,
        ) -> RepeatedRoundtripResult:
    """Run consecutive KEYGEN/Encaps/DECAPS checks without retrying failures.

    Args:
        client: Connected board client with keygen and decaps operations.
        tool_command: Program and fixed leading arguments for the reference tool.
        rounds: Positive number of complete attempts to run.
        modify: Whether each attempt checks implicit rejection instead.
        seed_provider: Source for each round's 64 seed and 32 message bytes.
        work_dir: Optional root for per-round tool files.
        tool_timeout_s: Deadline for each reference tool invocation in seconds.

    Returns:
        Per-round host timing and shared-secret comparison results. PL cycles
        are None because protocol version 1 has no cycle-count diagnostic.

    Raises:
        ValueError: If rounds is not a positive integer.
        RepeatedRoundtripError: If one attempt fails due to a board or tool
            error. Its result contains every completed prior measurement.
    """
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds <= 0:
        raise ValueError("rounds must be a positive integer")

    samples = []
    for round_index in range(1, rounds + 1):
        iteration_dir = Path(work_dir) / f"round-{round_index:04d}" if work_dir else None
        started = time.perf_counter()
        try:
            result = run_roundtrip(
                client, tool_command, modify=modify,
                seed_provider=seed_provider, work_dir=iteration_dir,
                tool_timeout_s=tool_timeout_s)
        except (BoardError, RoundtripError, OSError, ValueError) as exc:
            partial = RepeatedRoundtripResult(rounds, tuple(samples))
            raise RepeatedRoundtripError(
                f"repeated run stopped at round {round_index} after "
                f"{partial.completed_rounds} completed rounds: {exc}", partial) from exc
        elapsed = time.perf_counter() - started
        samples.append(RoundtripMeasurement(
            round_index, result.session_id, result.matched, elapsed, None,
            PL_CYCLE_COUNT_UNAVAILABLE_REASON))
    return RepeatedRoundtripResult(rounds, tuple(samples))


def _require_length(value: bytes, expected: int, name: str) -> None:
    """Raise ValueError unless value is bytes of exactly expected length.

    Args:
        value: Object to validate.
        expected: Required length in bytes.
        name: Parameter name used in the error message.
    """
    if not isinstance(value, bytes) or len(value) != expected:
        raise ValueError(f"{name} must be exactly {expected} bytes")


def implicit_rejection_key(z: bytes, ciphertext: bytes) -> bytes:
    """Return the implicit-rejection key J(z || ciphertext).

    Args:
        z: The 32-byte implicit-rejection seed from the secret key seeds.
        ciphertext: The exact 1088-byte ciphertext that failed validation.

    Returns:
        The 32-byte SHAKE256 digest of z followed by the ciphertext.

    Raises:
        ValueError: If z or ciphertext has the wrong length.
    """
    _require_length(z, Z_SIZE, "z")
    _require_length(ciphertext, CIPHERTEXT_SIZE, "ciphertext")
    return hashlib.shake_256(z + ciphertext).digest(SHARED_SECRET_SIZE)


def modify_ciphertext(ciphertext: bytes) -> bytes:
    """Return a copy of the ciphertext with one fixed bit flipped.

    Args:
        ciphertext: The exact 1088-byte ciphertext to copy. It is not changed.

    Returns:
        A new 1088-byte ciphertext with MODIFIED_BIT_MASK XORed into
        byte MODIFIED_BYTE_INDEX.

    Raises:
        ValueError: If ciphertext does not have exactly 1088 bytes.
    """
    _require_length(ciphertext, CIPHERTEXT_SIZE, "ciphertext")
    modified = bytearray(ciphertext)
    modified[MODIFIED_BYTE_INDEX] ^= MODIFIED_BIT_MASK
    return bytes(modified)


def run_reference_encaps(tool_command: Sequence[str], public_key: bytes,
                         message: bytes, work_dir: Path,
                         timeout_s: float = DEFAULT_TOOL_TIMEOUT_S,
                         ) -> tuple[bytes, bytes]:
    """Run the reference encapsulation tool on one public key and message.

    Args:
        tool_command: Program and fixed leading arguments. The four file
            paths are appended after these entries.
        public_key: Exact 1184-byte public key written to pk.bin.
        message: Exact 32-byte message seed written to m.bin.
        work_dir: Existing directory that receives pk.bin, m.bin, ct.bin,
            and expected_key.bin.
        timeout_s: Tool deadline in seconds.

    Returns:
        A tuple of the 1088-byte ciphertext and the 32-byte shared secret.

    Raises:
        ValueError: If public_key or message has the wrong length.
        RoundtripError: If the tool cannot run, times out, exits nonzero,
            or writes outputs of the wrong size.
    """
    _require_length(public_key, PUBLIC_KEY_SIZE, "public_key")
    _require_length(message, MESSAGE_SIZE, "message")
    pk_path = work_dir / "pk.bin"
    m_path = work_dir / "m.bin"
    ct_path = work_dir / "ct.bin"
    key_path = work_dir / "expected_key.bin"
    _write_inputs(pk_path, public_key, m_path, message, ct_path, key_path)
    command = [*tool_command, str(pk_path), str(m_path), str(ct_path),
               str(key_path)]
    completed = _run_tool(command, timeout_s)
    return _read_outputs(ct_path, key_path, completed)


def _write_inputs(pk_path: Path, public_key: bytes, m_path: Path,
                  message: bytes, ct_path: Path, key_path: Path) -> None:
    """Write tool inputs and remove stale tool outputs from a previous run.

    Args:
        pk_path: Destination for the public key bytes.
        public_key: Exact public key bytes to write.
        m_path: Destination for the message bytes.
        message: Exact message bytes to write.
        ct_path: Ciphertext output path cleared before the tool runs.
        key_path: Shared-secret output path cleared before the tool runs.

    Raises:
        RoundtripError: If a file cannot be written or removed.
    """
    try:
        pk_path.write_bytes(public_key)
        m_path.write_bytes(message)
        ct_path.unlink(missing_ok=True)
        key_path.unlink(missing_ok=True)
    except OSError as exc:
        raise RoundtripError(f"cannot prepare reference tool files: {exc}") from exc


def _run_tool(command: list[str], timeout_s: float) -> subprocess.CompletedProcess:
    """Run the reference tool and return its completed process record.

    Args:
        command: Full argument vector, program first.
        timeout_s: Tool deadline in seconds.

    Returns:
        The completed process with captured text output and a zero or
        nonzero return code. The caller checks the return code.

    Raises:
        RoundtripError: If the program cannot start or exceeds timeout_s.
    """
    try:
        return subprocess.run(command, capture_output=True, text=True,
                              timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RoundtripError(
            f"reference tool exceeded its {timeout_s} second deadline") from exc
    except OSError as exc:
        raise RoundtripError(f"cannot run reference tool: {exc}") from exc


def _read_outputs(ct_path: Path, key_path: Path,
                  completed: subprocess.CompletedProcess) -> tuple[bytes, bytes]:
    """Validate the tool exit status and read its output files.

    Args:
        ct_path: File the tool writes the ciphertext to.
        key_path: File the tool writes the shared secret to.
        completed: Completed process whose return code and stderr are checked.

    Returns:
        A tuple of the 1088-byte ciphertext and the 32-byte shared secret.

    Raises:
        RoundtripError: If the exit status is nonzero, a file is missing,
            or an output has the wrong size.
    """
    if completed.returncode != 0:
        detail = completed.stderr.strip()
        raise RoundtripError(
            f"reference tool exited with status {completed.returncode}"
            + (f": {detail}" if detail else ""))
    try:
        ciphertext = ct_path.read_bytes()
        expected_key = key_path.read_bytes()
    except OSError as exc:
        raise RoundtripError(f"reference tool did not write its outputs: {exc}") from exc
    if len(ciphertext) != CIPHERTEXT_SIZE:
        raise RoundtripError(
            f"reference tool wrote {len(ciphertext)} ciphertext bytes, "
            f"expected {CIPHERTEXT_SIZE}")
    if len(expected_key) != SHARED_SECRET_SIZE:
        raise RoundtripError(
            f"reference tool wrote {len(expected_key)} key bytes, "
            f"expected {SHARED_SECRET_SIZE}")
    return ciphertext, expected_key


def _random_bytes(seed_provider: Callable[[int], bytes], size: int,
                  name: str) -> bytes:
    """Obtain random bytes from the provider and check their length.

    Args:
        seed_provider: Callable that returns size random bytes.
        size: Required number of bytes.
        name: Label used in the error message.

    Returns:
        The validated bytes.

    Raises:
        ValueError: If the provider returns the wrong type or length.
    """
    value = seed_provider(size)
    _require_length(value, size, name)
    return value


def _prepare_work_dir(work_dir: Path) -> Path:
    """Create the work directory and its parents when they are missing.

    Args:
        work_dir: Directory to create or reuse.

    Returns:
        The same directory as a Path object.

    Raises:
        RoundtripError: If the directory cannot be created.
    """
    directory = Path(work_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RoundtripError(f"cannot create work directory: {exc}") from exc
    return directory


def run_roundtrip(client, tool_command: Sequence[str], *,
                  modify: bool = False,
                  seed_provider: Callable[[int], bytes] = secrets.token_bytes,
                  work_dir: Path | None = None,
                  tool_timeout_s: float = DEFAULT_TOOL_TIMEOUT_S,
                  ) -> RoundtripResult:
    """Generate a board key, encapsulate on the host, and decapsulate on the board.

    The client is duck typed. It must provide keygen(seeds) returning an
    object with session_id and public_key attributes, and decaps(session_id,
    ciphertext) returning the 32-byte board shared secret.

    Args:
        client: Connected board client with keygen and decaps methods.
        tool_command: Program and fixed leading arguments for the reference tool.
        modify: When true, flip one ciphertext bit and expect the
            implicit-rejection key instead of the honest shared secret.
        seed_provider: Callable that returns n random bytes for input n.
            It supplies the 64 key seeds and the 32 message bytes.
        work_dir: Optional directory that keeps the tool files. When None,
            a temporary directory is used and removed afterward.
        tool_timeout_s: Reference tool deadline in seconds.

    Returns:
        A RoundtripResult. Key material is not included in the result.

    Raises:
        ValueError: If seed_provider returns the wrong length.
        RoundtripError: If the tool fails or the board returns a public key
            of the wrong length.
        BoardError: If the client raises it. It propagates unchanged.
    """
    seeds = _random_bytes(seed_provider, SEED_SIZE, "seeds")
    keygen = client.keygen(seeds)
    if len(keygen.public_key) != PUBLIC_KEY_SIZE:
        raise RoundtripError("board returned an invalid public-key size")
    message = _random_bytes(seed_provider, MESSAGE_SIZE, "message")
    if work_dir is None:
        with tempfile.TemporaryDirectory() as temp_dir:
            return _round_trip(client, tool_command, seeds, keygen,
                               message, Path(temp_dir), modify, tool_timeout_s)
    directory = _prepare_work_dir(work_dir)
    return _round_trip(client, tool_command, seeds, keygen, message,
                       directory, modify, tool_timeout_s)


def _round_trip(client, tool_command: Sequence[str], seeds: bytes, keygen,
                message: bytes, directory: Path, modify: bool,
                tool_timeout_s: float) -> RoundtripResult:
    """Run encapsulation and the matching decapsulation for one keygen result.

    Args:
        client: Connected board client with a decaps method.
        tool_command: Program and fixed leading arguments for the reference tool.
        seeds: The 64 key seeds used for keygen. The bytes at Z_OFFSET
            onward form the implicit-rejection seed z.
        keygen: KeygenResult holding the session_id and 1184-byte public key.
        message: The 32-byte message seed passed to the tool.
        directory: Directory that receives the tool files.
        modify: When true, use the modified-ciphertext path.
        tool_timeout_s: Reference tool deadline in seconds.

    Returns:
        The RoundtripResult for this exchange.
    """
    ciphertext, reference_key = run_reference_encaps(
        tool_command, keygen.public_key, message, directory, tool_timeout_s)
    if modify:
        return _modified_round_trip(client, seeds, keygen.session_id,
                                    ciphertext, reference_key)
    board_key = client.decaps(keygen.session_id, ciphertext)
    matched = hmac.compare_digest(board_key, reference_key)
    return RoundtripResult(keygen.session_id, False, matched)


def _modified_round_trip(client, seeds: bytes, session_id: int,
                         ciphertext: bytes,
                         reference_key: bytes) -> RoundtripResult:
    """Decapsulate a one-bit-modified ciphertext and check implicit rejection.

    Args:
        client: Connected board client with a decaps method.
        seeds: The 64 key seeds. Bytes from Z_OFFSET onward form z.
        session_id: Board session identifier used for the DECAPS request.
        ciphertext: The unmodified 1088-byte ciphertext from the tool.
        reference_key: The honest 32-byte shared secret from the tool.

    Returns:
        The RoundtripResult with modified_ciphertext set to True. It matches
        only when the board returns the implicit-rejection key and the honest
        key differs from that key.
    """
    modified = modify_ciphertext(ciphertext)
    expected = implicit_rejection_key(seeds[Z_OFFSET:], modified)
    board_key = client.decaps(session_id, modified)
    honest_differs = not hmac.compare_digest(reference_key, expected)
    matched = hmac.compare_digest(board_key, expected) and honest_differs
    return RoundtripResult(session_id, True, matched)
