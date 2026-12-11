"""Validate and score structured code-review assessments.

Design notes
------------
* All score arithmetic uses :class:`decimal.Decimal`, never binary floats.
  With floats, a perfect-looking ``70.00`` could be computed as
  ``69.99999999999999`` and classified below the 70 threshold (the original
  implementation did this for e.g. 3.5 on every criterion).
* The outcome is decided from the *reported* score (rounded half-up to two
  decimal places), so the number a reader sees and the outcome label can never
  disagree.
* Input is validated strictly and fails with :class:`AssessmentError` -- never
  with an unrelated exception such as ``OverflowError`` -- so callers only need
  to handle one error type.
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

RUBRIC_VERSION = "1.0"
MAX_SUBMISSION_ID_LENGTH = 200
MAX_NOTES_LENGTH = 10_000

_MAX_SCORE = Decimal(5)
_TWO_PLACES = Decimal("0.01")
_STRONG_THRESHOLD = Decimal(85)
_ACCEPTABLE_THRESHOLD = Decimal(70)
# Bidirectional-text controls can visually reorder terminal/log output.
_BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


class AssessmentError(ValueError):
    """Raised when an assessment does not satisfy the input contract."""


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    weight: float  # fraction of the total, e.g. 0.35


@dataclass(frozen=True)
class Rubric:
    """An ordered set of weighted criteria whose weights sum to exactly 1."""

    version: str
    criteria: tuple[Criterion, ...]

    def __post_init__(self) -> None:
        if not self.criteria:
            raise ValueError("a rubric needs at least one criterion")
        keys = [criterion.key for criterion in self.criteria]
        if len(set(keys)) != len(keys):
            raise ValueError("criterion keys must be unique")
        weights = [_weight(criterion) for criterion in self.criteria]
        if any(weight <= 0 for weight in weights):
            raise ValueError("criterion weights must be positive")
        if sum(weights) != Decimal(1):
            raise ValueError(f"criterion weights must sum to exactly 1, got {sum(weights)}")


def _weight(criterion: Criterion) -> Decimal:
    # str() of a float is its shortest round-tripping decimal form: 0.35 -> "0.35".
    return Decimal(str(criterion.weight))


DEFAULT_CRITERIA = (
    Criterion("correctness", "Functional correctness", 0.35),
    Criterion("edge_cases", "Edge-case handling", 0.20),
    Criterion("readability", "Readability and maintainability", 0.15),
    Criterion("testing", "Test quality", 0.20),
    Criterion("explanation", "Technical explanation", 0.10),
)
DEFAULT_RUBRIC = Rubric(RUBRIC_VERSION, DEFAULT_CRITERIA)


def _score(value: Any, key: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AssessmentError(f"'{key}' must be a number from 0 to 5")
    if isinstance(value, float) and value != value:  # NaN
        raise AssessmentError(f"'{key}' must be a finite number from 0 to 5")
    # Decimal(int) is exact for arbitrarily large ints (no OverflowError) and
    # Decimal(str(float)) uses the shortest repr; infinities parse and then
    # fail the range check below.
    number = Decimal(value) if isinstance(value, int) else Decimal(str(value))
    if not Decimal(0) <= number <= _MAX_SCORE:
        raise AssessmentError(f"'{key}' must be between 0 and 5")
    # Normalise -0.0 so it never leaks into the JSON output as "-0.0".
    return Decimal(0) if number == 0 else number


def _check_text(value: str, field: str, *, max_length: int, allow_newlines: bool) -> None:
    if len(value) > max_length:
        raise AssessmentError(f"'{field}' must be at most {max_length} characters")
    for char in value:
        if char in _BIDI_CONTROLS:
            raise AssessmentError(f"'{field}' must not contain bidirectional control characters")
        if unicodedata.category(char) == "Cc" and not (allow_newlines and char in "\n\r\t"):
            raise AssessmentError(f"'{field}' must not contain control characters")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise AssessmentError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise AssessmentError(f"JSON constant {name} is not allowed")


def parse_assessment_json(text: str) -> Any:
    """Parse assessment JSON strictly.

    Unlike ``json.loads`` defaults this rejects duplicate object keys (where the
    last value would otherwise silently win) and the non-standard constants
    ``NaN``/``Infinity``/``-Infinity``. Malformed or excessively nested input
    raises :class:`AssessmentError`.
    """
    try:
        return json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise AssessmentError(f"invalid JSON: {exc}") from exc
    except RecursionError as exc:
        raise AssessmentError("invalid JSON: nesting is too deep") from exc


def evaluate_assessment(payload: Any, rubric: Rubric = DEFAULT_RUBRIC) -> dict[str, Any]:
    """Return a weighted score and transparent criterion-level breakdown.

    Input shape: ``{"submission_id": str, "scores": {criterion_key: 0..5},
    "blocking_issue": bool, "reviewer_notes": str}``. ``blocking_issue`` and
    ``reviewer_notes`` are optional.

    Scoring: each criterion contributes ``score / 5 * weight * 100`` points; the
    total is rounded half-up to two decimals. Outcome: a blocking issue forces
    ``needs_changes``; otherwise ``strong`` (>= 85), ``acceptable`` (>= 70) or
    ``needs_review``, judged on the rounded total. Per-criterion
    ``weighted_points`` are each rounded independently, so they may differ from
    the total by a few hundredths.

    Scores are decision support, not an automated hiring or merge decision.
    """
    if not isinstance(payload, dict):
        raise AssessmentError("assessment must be a JSON object")
    submission_id = payload.get("submission_id")
    if not isinstance(submission_id, str) or not submission_id.strip():
        raise AssessmentError("'submission_id' must be a non-empty string")
    _check_text(submission_id, "submission_id", max_length=MAX_SUBMISSION_ID_LENGTH, allow_newlines=False)
    scores = payload.get("scores")
    if not isinstance(scores, dict):
        raise AssessmentError("'scores' must be an object")

    expected = {criterion.key for criterion in rubric.criteria}
    missing = expected - scores.keys()
    extra = scores.keys() - expected
    if missing:
        raise AssessmentError(f"missing score(s): {', '.join(sorted(missing))}")
    if extra:
        raise AssessmentError(f"unknown score key(s): {', '.join(sorted(map(str, extra)))}")

    blocking_issue = payload.get("blocking_issue", False)
    if not isinstance(blocking_issue, bool):
        raise AssessmentError("'blocking_issue' must be a boolean")
    notes = payload.get("reviewer_notes", "")
    if not isinstance(notes, str):
        raise AssessmentError("'reviewer_notes' must be a string")
    _check_text(notes, "reviewer_notes", max_length=MAX_NOTES_LENGTH, allow_newlines=True)

    breakdown = []
    with localcontext() as context:
        context.prec = 120  # far more than any input can need: arithmetic stays exact
        total = Decimal(0)
        for criterion in rubric.criteria:
            raw = _score(scores[criterion.key], criterion.key)
            points = raw / _MAX_SCORE * _weight(criterion) * 100
            total += points
            breakdown.append({
                "criterion": criterion.key,
                "label": criterion.label,
                "score": float(raw),
                "weight": criterion.weight,
                "weighted_points": float(points.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            })
        reported = total.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    if blocking_issue:
        outcome = "needs_changes"
    elif reported >= _STRONG_THRESHOLD:
        outcome = "strong"
    elif reported >= _ACCEPTABLE_THRESHOLD:
        outcome = "acceptable"
    else:
        outcome = "needs_review"

    return {
        "submission_id": submission_id.strip(),
        "rubric_version": rubric.version,
        "weighted_score": float(reported),
        "outcome": outcome,
        "blocking_issue": blocking_issue,
        "criteria": breakdown,
        "reviewer_notes": notes.strip(),
        "decision_policy": "Advisory score only; a qualified human reviewer makes the final decision.",
    }
