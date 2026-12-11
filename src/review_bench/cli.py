"""Command-line interface for review-bench.

Exit codes: 0 success; 2 invalid input, unreadable file, or bad usage.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

from . import __version__
from .engine import AssessmentError, evaluate_assessment, parse_assessment_json

#: Largest assessment file accepted (an assessment is a few hundred bytes).
MAX_INPUT_BYTES = 1_048_576


def _read_limited(stream: BinaryIO, source: str) -> bytes:
    data = stream.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise AssessmentError(f"{source} is larger than {MAX_INPUT_BYTES} bytes")
    return data


def _load(path: str) -> object:
    if path == "-":
        raw = _read_limited(sys.stdin.buffer, "standard input")
    else:
        with Path(path).open("rb") as handle:
            raw = _read_limited(handle, path)
    try:
        # utf-8-sig tolerates the BOM that some Windows editors prepend.
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AssessmentError(f"input is not valid UTF-8: {exc.reason}") from exc
    return parse_assessment_json(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review-bench",
        description="Score a structured code review assessment (advisory output only).",
    )
    parser.add_argument("assessment", help="path to the assessment JSON file, or '-' for standard input")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = evaluate_assessment(_load(args.assessment))
    except (OSError, AssessmentError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        sys.stdout.flush()
    except BrokenPipeError:
        # The consumer (e.g. `| head`) closed early; not an error in this tool.
        _silence_stdout()
        return 0
    return 0


def _silence_stdout() -> None:
    """Point stdout at /dev/null so interpreter shutdown does not re-raise EPIPE."""
    # Suppressed errors: stdout is not a real file (e.g. when redirected under test).
    with contextlib.suppress(OSError, ValueError, AttributeError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


if __name__ == "__main__":
    raise SystemExit(main())
