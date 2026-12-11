import copy
import itertools
import json
import unittest
from fractions import Fraction
from typing import Any

from review_bench.engine import (
    DEFAULT_CRITERIA,
    MAX_NOTES_LENGTH,
    MAX_SUBMISSION_ID_LENGTH,
    AssessmentError,
    Criterion,
    Rubric,
    evaluate_assessment,
    parse_assessment_json,
)

KEYS = [criterion.key for criterion in DEFAULT_CRITERIA]
BASE: dict[str, Any] = {
    "submission_id": "case-17",
    "scores": {"correctness": 5, "edge_cases": 5, "readability": 5, "testing": 5, "explanation": 5},
}


def with_scores(value: Any) -> dict[str, Any]:
    """Assessment with every criterion set to `value`."""
    return {**BASE, "scores": dict.fromkeys(KEYS, value)}


class EvaluationTests(unittest.TestCase):
    # --- the original behaviours -------------------------------------------------
    def test_perfect_score(self) -> None:
        result = evaluate_assessment(BASE)
        self.assertEqual(result["weighted_score"], 100.0)
        self.assertEqual(result["outcome"], "strong")

    def test_blocking_issue_overrides_score(self) -> None:
        result = evaluate_assessment({**BASE, "blocking_issue": True})
        self.assertEqual(result["outcome"], "needs_changes")

    def test_weighted_score(self) -> None:
        scores = {"correctness": 4, "edge_cases": 3, "readability": 5, "testing": 4, "explanation": 5}
        result = evaluate_assessment({**BASE, "scores": scores})
        self.assertEqual(result["weighted_score"], 81.0)
        self.assertEqual(result["outcome"], "acceptable")

    def test_missing_criterion_rejected(self) -> None:
        with self.assertRaises(AssessmentError):
            evaluate_assessment({**BASE, "scores": {"correctness": 5}})

    def test_out_of_range_score_rejected(self) -> None:
        scores = {**BASE["scores"], "testing": 6}
        with self.assertRaises(AssessmentError):
            evaluate_assessment({**BASE, "scores": scores})

    def test_boolean_is_not_numeric_score(self) -> None:
        scores = {**BASE["scores"], "testing": True}
        with self.assertRaises(AssessmentError):
            evaluate_assessment({**BASE, "scores": scores})

    def test_bad_blocking_flag_rejected(self) -> None:
        with self.assertRaises(AssessmentError):
            evaluate_assessment({**BASE, "blocking_issue": "false"})

    # --- threshold correctness (regression for the binary-float bug) --------------
    def test_exactly_70_is_acceptable_not_needs_review(self) -> None:
        # 3.5 on every criterion is exactly 70.00 points. With binary floats the
        # original code computed 69.99999999999999 and returned "needs_review"
        # while displaying 70.0.
        result = evaluate_assessment(with_scores(3.5))
        self.assertEqual(result["weighted_score"], 70.0)
        self.assertEqual(result["outcome"], "acceptable")

    def test_exactly_85_is_strong(self) -> None:
        result = evaluate_assessment(with_scores(4.25))
        self.assertEqual(result["weighted_score"], 85.0)
        self.assertEqual(result["outcome"], "strong")

    def test_just_below_thresholds(self) -> None:
        self.assertEqual(evaluate_assessment(with_scores(4.2))["outcome"], "acceptable")  # 84.0
        self.assertEqual(evaluate_assessment(with_scores(3.4))["outcome"], "needs_review")  # 68.0
        self.assertEqual(evaluate_assessment(with_scores(3.499))["weighted_score"], 69.98)
        self.assertEqual(evaluate_assessment(with_scores(3.499))["outcome"], "needs_review")

    def test_outcome_is_judged_on_the_reported_rounded_score(self) -> None:
        # 3.4998 -> 69.996 points, reported (rounded) as 70.0, so the label must
        # agree with the number a reader sees.
        result = evaluate_assessment(with_scores(3.4998))
        self.assertEqual(result["weighted_score"], 70.0)
        self.assertEqual(result["outcome"], "acceptable")

    def test_strong_label_is_judged_on_the_reported_rounded_score(self) -> None:
        # 4.2499 -> 84.998 points, reported as 85.0 -> must be "strong".
        result = evaluate_assessment(with_scores(4.2499))
        self.assertEqual(result["weighted_score"], 85.0)
        self.assertEqual(result["outcome"], "strong")
        # 4.2497 -> 84.994 points, reported as 84.99 -> must stay "acceptable".
        result = evaluate_assessment(with_scores(4.2497))
        self.assertEqual(result["weighted_score"], 84.99)
        self.assertEqual(result["outcome"], "acceptable")

    def test_every_half_cent_tie_rounds_up_exactly(self) -> None:
        """Scores k * 0.00025 give a single-criterion total of k * 0.005: every odd k is an
        exact tie at the third decimal, where binary floats round unpredictably."""
        single = Rubric("tie", (Criterion("only", "Only", 1.0),))
        ties = 0
        for k in range(0, 20_001):
            score = k * Fraction(1, 4000)  # exactly representable as a short decimal string
            text = repr(float(score))
            exact_points = Fraction(text) * 20
            expected = Fraction(int(exact_points * 100 + Fraction(1, 2)), 100)
            payload = {"submission_id": "t", "scores": {"only": float(text)}}
            result = evaluate_assessment(payload, rubric=single)
            self.assertEqual(Fraction(repr(result["weighted_score"])), expected, text)
            ties += k % 2
        self.assertEqual(ties, 10_000)

    def test_rounding_is_half_up_not_banker_or_binary(self) -> None:
        single = Rubric("test", (Criterion("only", "Only", 1.0),))  # total = score * 20

        def total(score: float) -> float:
            result = evaluate_assessment(
                {"submission_id": "r", "scores": {"only": score}}, rubric=single
            )
            return float(result["weighted_score"])

        self.assertEqual(total(4.24975), 85.0)   # 84.995 -> 85.00 (half up)
        self.assertEqual(total(4.24974), 84.99)  # 84.9948 -> 84.99
        self.assertEqual(total(0.00025), 0.01)   # 0.005 -> 0.01 (half up)
        self.assertEqual(total(0.00024), 0.0)

    def test_reported_score_matches_independent_fraction_oracle_and_labels_agree(self) -> None:
        """Compare against exact rational arithmetic over a grid (7**5 = 16,807 cases)."""
        levels = [0, 1.5, 3, 3.5, 4.25, 4.5, 5]
        weights = [Fraction(str(criterion.weight)) for criterion in DEFAULT_CRITERIA]
        checked = 0
        for combo in itertools.product(levels, repeat=5):
            exact = sum(Fraction(str(s)) / 5 * w * 100 for s, w in zip(combo, weights, strict=True))
            rounded = Fraction(int(exact * 100 + Fraction(1, 2)), 100)  # half-up (exact >= 0)
            result = evaluate_assessment({**BASE, "scores": dict(zip(KEYS, combo, strict=True))})
            self.assertEqual(Fraction(str(result["weighted_score"])), rounded, combo)
            expected = "strong" if rounded >= 85 else "acceptable" if rounded >= 70 else "needs_review"
            self.assertEqual(result["outcome"], expected, combo)
            checked += 1
        self.assertEqual(checked, 7**5)

    # --- numeric input validation --------------------------------------------------
    def test_non_finite_and_huge_numbers_raise_assessment_error(self) -> None:
        bad_numbers = (
            float("nan"), float("inf"), float("-inf"), 10**400, -(10**400), 1e308, -0.0001, 5.0000001,
        )
        for bad in bad_numbers:
            with self.subTest(bad=bad), self.assertRaises(AssessmentError):
                evaluate_assessment(with_scores(bad))

    def test_boundaries_zero_and_five_accepted_and_negative_zero_normalised(self) -> None:
        self.assertEqual(evaluate_assessment(with_scores(0))["weighted_score"], 0.0)
        self.assertEqual(evaluate_assessment(with_scores(5.0))["weighted_score"], 100.0)
        result = evaluate_assessment(with_scores(-0.0))
        self.assertEqual(json.dumps(result["weighted_score"]), "0.0")
        self.assertEqual(json.dumps(result["criteria"][0]["score"]), "0.0")

    def test_non_numeric_scores_rejected(self) -> None:
        for bad in ("5", None, [5], {"v": 5}, "NaN"):
            with self.subTest(bad=bad), self.assertRaises(AssessmentError):
                evaluate_assessment(with_scores(bad))

    # --- structure validation ------------------------------------------------------
    def test_payload_must_be_an_object(self) -> None:
        bad_payloads: list[Any] = [None, [], "x", 5, 1.5]
        for bad in bad_payloads:
            with self.subTest(bad=bad), self.assertRaises(AssessmentError):
                evaluate_assessment(bad)

    def test_scores_must_be_an_object_with_exact_keys(self) -> None:
        with self.assertRaisesRegex(AssessmentError, "'scores' must be an object"):
            evaluate_assessment({"submission_id": "a", "scores": [5, 5, 5, 5, 5]})
        with self.assertRaisesRegex(AssessmentError, "unknown score key.*bonus"):
            evaluate_assessment({**BASE, "scores": {**BASE["scores"], "bonus": 5}})
        with self.assertRaisesRegex(AssessmentError, "missing score.*edge_cases.*readability"):
            evaluate_assessment({**BASE, "scores": {"correctness": 5, "testing": 5, "explanation": 5}})

    # --- text field validation -----------------------------------------------------
    def test_submission_id_rules(self) -> None:
        for bad in (None, 7, "", "   ", "a" * (MAX_SUBMISSION_ID_LENGTH + 1), "a\x00b", "a\nb", "a\x1b[31m",
                    "abc\u202edef", "x\u2066y"):
            with self.subTest(bad=bad), self.assertRaises(AssessmentError):
                evaluate_assessment({**BASE, "submission_id": bad})
        ok = "a" * MAX_SUBMISSION_ID_LENGTH
        self.assertEqual(evaluate_assessment({**BASE, "submission_id": ok})["submission_id"], ok)
        self.assertEqual(evaluate_assessment({**BASE, "submission_id": "  sp  "})["submission_id"], "sp")
        # Non-ASCII identifiers are fine.
        self.assertEqual(evaluate_assessment({**BASE, "submission_id": "提交-é"})["submission_id"], "提交-é")

    def test_reviewer_notes_rules(self) -> None:
        for bad in (5, ["x"], "a" * (MAX_NOTES_LENGTH + 1), "bad\x00nul", "esc\x1b[2J", "flip\u202e"):
            with self.subTest(bad=bad), self.assertRaises(AssessmentError):
                evaluate_assessment({**BASE, "reviewer_notes": bad})
        notes = "line one\n\tline two\r\n"
        stored = evaluate_assessment({**BASE, "reviewer_notes": notes})["reviewer_notes"]
        self.assertEqual(stored, notes.strip())
        self.assertEqual(evaluate_assessment(BASE)["reviewer_notes"], "")

    # --- purity / stability --------------------------------------------------------
    def test_input_is_not_mutated_and_output_is_repeatable(self) -> None:
        payload = {**BASE, "scores": {**BASE["scores"], "testing": 3.5}, "reviewer_notes": " n "}
        snapshot = copy.deepcopy(payload)
        first = evaluate_assessment(payload)
        second = evaluate_assessment(payload)
        self.assertEqual(payload, snapshot)
        self.assertEqual(json.dumps(first), json.dumps(second))

    def test_output_contract(self) -> None:
        result = evaluate_assessment(BASE)
        self.assertEqual(
            list(result),
            ["submission_id", "rubric_version", "weighted_score", "outcome", "blocking_issue",
             "criteria", "reviewer_notes", "decision_policy"],
        )
        self.assertEqual([c["criterion"] for c in result["criteria"]], KEYS)
        points = sum(c["weighted_points"] for c in result["criteria"])
        self.assertAlmostEqual(points, result["weighted_score"], places=1)
        json.dumps(result, allow_nan=False)  # strictly JSON-serialisable


class RubricTests(unittest.TestCase):
    def test_default_weights_sum_to_exactly_one(self) -> None:
        Rubric("v", DEFAULT_CRITERIA)  # does not raise

    def test_invalid_rubrics_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Rubric("v", ())
        with self.assertRaisesRegex(ValueError, "sum to exactly 1"):
            Rubric("v", (Criterion("a", "A", 0.5), Criterion("b", "B", 0.4)))
        with self.assertRaisesRegex(ValueError, "unique"):
            Rubric("v", (Criterion("a", "A", 0.5), Criterion("a", "A2", 0.5)))
        with self.assertRaisesRegex(ValueError, "positive"):
            Rubric("v", (Criterion("a", "A", 1.5), Criterion("b", "B", -0.5)))

    def test_custom_rubric_is_used_and_versioned(self) -> None:
        rubric = Rubric("2.0-test", (Criterion("a", "A", 0.7), Criterion("b", "B", 0.3)))
        result = evaluate_assessment({"submission_id": "x", "scores": {"a": 5, "b": 0}}, rubric=rubric)
        self.assertEqual(result["weighted_score"], 70.0)
        self.assertEqual(result["rubric_version"], "2.0-test")
        with self.assertRaises(AssessmentError):  # default keys are unknown to this rubric
            evaluate_assessment(BASE, rubric=rubric)


class ParseJsonTests(unittest.TestCase):
    def test_valid_json_round_trips(self) -> None:
        self.assertEqual(parse_assessment_json('{"a": [1, 2.5, null]}'), {"a": [1, 2.5, None]})

    def test_duplicate_keys_rejected_at_any_depth(self) -> None:
        for text in ('{"a": 1, "a": 2}', '{"scores": {"testing": 1, "testing": 5}}', '[{"x": 1, "x": 1}]'):
            with self.subTest(text=text), self.assertRaisesRegex(AssessmentError, "duplicate JSON key"):
                parse_assessment_json(text)

    def test_non_standard_constants_rejected(self) -> None:
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant), self.assertRaisesRegex(AssessmentError, "not allowed"):
                parse_assessment_json(f'{{"scores": {{"testing": {constant}}}}}')

    def test_malformed_and_excessively_nested_json_raise_assessment_error(self) -> None:
        for text in ("", "{", '{"a": }', "not json", "[1,]"):
            with self.subTest(text=text), self.assertRaisesRegex(AssessmentError, "invalid JSON"):
                parse_assessment_json(text)
        with self.assertRaisesRegex(AssessmentError, "nesting is too deep"):
            parse_assessment_json("[" * 200_000)


if __name__ == "__main__":
    unittest.main()
