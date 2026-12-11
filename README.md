# Code Review Bench (Python)

A deterministic, explainable scoring engine for structured human evaluations of code submissions. It validates a rubric-shaped JSON assessment, computes a weighted score with exact decimal arithmetic, applies an advisory outcome policy, and prints a machine-readable report.

## Run
Python 3.10+, standard library only.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"                    # [dev] adds ruff, mypy, coverage
python -m unittest discover -s tests -v
review-bench examples/sample-assessment.json         # or: python -m review_bench …, or '-' for stdin
```
Without installing: `PYTHONPATH=src python -m unittest discover -s tests` and `PYTHONPATH=src python -m review_bench examples/sample-assessment.json`.

Exit codes: `0` success; `2` invalid input, unreadable file, or bad usage (message on stderr, no traceback).

## Rubric and policy (rubric version 1.0)
Correctness 35 %, edge cases 20 %, readability 15 %, testing 20 %, explanation 10 %; each scored 0–5 (any finite decimal in range). Each criterion contributes `score/5 × weight × 100` points. The total is rounded **half-up to two decimals**, and the outcome is judged on that **reported** score: a blocking issue → `needs_changes`; else `strong` (≥ 85), `acceptable` (≥ 70), `needs_review` (< 70). Per-criterion `weighted_points` are rounded independently and may differ from the total by a few hundredths. The output includes `rubric_version`.

> Note: classifying on the rounded score means `84.995` reports as `85.00` (`strong`), guaranteeing the displayed score and outcome label never disagree.

## Input contract
`{"submission_id": str, "scores": {…five keys…}, "blocking_issue": bool (optional), "reviewer_notes": str (optional)}`.
`submission_id`: non-empty, ≤ 200 chars, no control or bidirectional-override characters. `reviewer_notes`: ≤ 10,000 chars, newlines/tabs allowed, other control and bidi characters rejected. JSON with **duplicate keys, `NaN`/`Infinity`, invalid UTF-8, nesting too deep, or files over 1 MiB is rejected.** Custom rubrics: `Rubric(version, criteria)` whose weights must sum to exactly 1.

## Architecture
`engine.py` (rubric, validation, Decimal scoring, strict JSON parsing) · `cli.py` (I/O boundary, `main(argv)` is testable) · `__main__.py` · `examples/` (sample + golden expected output) · `tests/` (unittest). Typed (`py.typed`); `mypy --strict` and `ruff` clean.

## Limitations
Scores are only as good as the human inputs; the tool does not run or inspect code. Real use would need reviewer calibration, audit trails, access control, and bias monitoring. No license file is included.
