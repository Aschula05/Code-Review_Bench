# Testing and Verification Guide

```sh
python -m venv .venv && . .venv/bin/activate
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
ruff check . && mypy
coverage run -m unittest discover -s tests && coverage report
review-bench examples/sample-assessment.json
```

## Verification Status
- **Verified:** CPython 3.12.3 (Linux).
- **Unverified environments:** Python 3.10, 3.11, 3.13, and GitHub Actions CI execution (workflow linted with `actionlint`).
- **Notes:**
  - Coverage metrics cover in-process unit tests; `__main__.py` is exercised via end-to-end subprocess tests.
  - `examples/sample-assessment.expected.json` serves as the golden reference output (total score `81.5` = `31.5 + 16.0 + 12.0 + 14.0 + 8.0`).
