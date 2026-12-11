"""Deterministic rubric-based code review evaluation."""
from .engine import (
    DEFAULT_CRITERIA,
    DEFAULT_RUBRIC,
    MAX_NOTES_LENGTH,
    MAX_SUBMISSION_ID_LENGTH,
    RUBRIC_VERSION,
    AssessmentError,
    Criterion,
    Rubric,
    evaluate_assessment,
    parse_assessment_json,
)

__version__ = "1.1.0"

__all__ = [
    "DEFAULT_CRITERIA",
    "DEFAULT_RUBRIC",
    "MAX_NOTES_LENGTH",
    "MAX_SUBMISSION_ID_LENGTH",
    "RUBRIC_VERSION",
    "AssessmentError",
    "Criterion",
    "Rubric",
    "__version__",
    "evaluate_assessment",
    "parse_assessment_json",
]
