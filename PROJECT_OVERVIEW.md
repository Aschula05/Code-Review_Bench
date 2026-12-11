# Project Overview — Python Code Review Bench

A deterministic, explainable rubric-scoring engine for structured human evaluations of code submissions. Built for Python 3.10+ using only the standard library, featuring strict JSON validation, exact `Decimal` arithmetic, advisory outcome classification, and a CLI.

## Design & Architecture
- **`src/review_bench/engine.py`:** Defines the `Rubric` and `Criterion` models, strict JSON parsing (`parse_assessment_json` rejecting duplicate keys, `NaN`/`Infinity`, excessive nesting, and control/bidi characters), exact `Decimal` half-up rounding, and `evaluate_assessment`.
- **`src/review_bench/cli.py` & `__main__.py`:** Implements the `review-bench` CLI supporting file paths and `-` (`stdin`), a 1 MiB input size limit, structured error reporting on `stderr` (exit code `2`), `--version`, and graceful `BrokenPipeError` handling.
- **`src/review_bench/__init__.py` & `py.typed`:** Public package exports and PEP 561 inline type marker (`mypy --strict` clean).
- **`examples/`:** Sample assessment input (`sample-assessment.json`) and verified golden output (`sample-assessment.expected.json`).
- **` tests/`:** Unit and subprocess CLI test suites (`test_engine.py`, `test_cli.py`), including a 16,807-case rational-arithmetic grid verification against `fractions.Fraction`.
- **`pyproject.toml` & `.github/workflows/ci.yml`:** Packaging metadata, developer tool configuration (`ruff`, `mypy`, `coverage`), and CI workflow.
