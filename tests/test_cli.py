import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from review_bench import __version__
from review_bench.cli import MAX_INPUT_BYTES, main

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample-assessment.json"
EXPECTED = ROOT / "examples" / "sample-assessment.expected.json"
VALID = {
    "submission_id": "cli-1",
    "scores": {"correctness": 5, "edge_cases": 5, "readability": 5, "testing": 5, "explanation": 5},
}


def run_main(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def write(self, name: str, data: bytes | str) -> str:
        path = self.tmp / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return str(path)

    def assert_clean_failure(self, argv_path: str, expected_fragment: str) -> None:
        code, out, err = run_main(argv_path)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("error: "), err)
        self.assertIn(expected_fragment, err)
        self.assertNotIn("Traceback", err)

    def test_sample_matches_golden_output(self) -> None:
        code, out, err = run_main(str(SAMPLE))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), json.loads(EXPECTED.read_text(encoding="utf-8")))
        # Byte-for-byte stability of the serialised form, not just the data.
        self.assertEqual(out, EXPECTED.read_text(encoding="utf-8"))

    def test_boundary_assessment_through_the_cli(self) -> None:
        scores = dict.fromkeys(VALID["scores"], 3.5)
        path = self.write("boundary.json", json.dumps({**VALID, "scores": scores}))
        code, out, _ = run_main(path)
        result = json.loads(out)
        self.assertEqual((code, result["weighted_score"], result["outcome"]), (0, 70.0, "acceptable"))

    def test_unicode_notes_are_emitted_unescaped(self) -> None:
        payload = {**VALID, "reviewer_notes": "très bien ✓"}
        path = self.write("u.json", json.dumps(payload, ensure_ascii=False))
        code, out, _ = run_main(path)
        self.assertEqual(code, 0)
        self.assertIn("très bien ✓", out)

    def test_utf8_bom_is_accepted(self) -> None:
        path = self.write("bom.json", b"\xef\xbb\xbf" + json.dumps(VALID).encode())
        self.assertEqual(run_main(path)[0], 0)

    def test_missing_file(self) -> None:
        self.assert_clean_failure(str(self.tmp / "absent.json"), "No such file")

    def test_directory_instead_of_file(self) -> None:
        self.assert_clean_failure(str(self.tmp), "")

    def test_invalid_utf8(self) -> None:
        self.assert_clean_failure(self.write("bad.json", b"\xff\xfe\x00{"), "not valid UTF-8")

    def test_invalid_json(self) -> None:
        self.assert_clean_failure(self.write("bad.json", "{not json"), "invalid JSON")

    def test_excessively_nested_json(self) -> None:
        self.assert_clean_failure(self.write("deep.json", "[" * 100_000), "nesting is too deep")

    def test_duplicate_keys_and_nan(self) -> None:
        duplicate = '{"submission_id":"a","submission_id":"b"}'
        self.assert_clean_failure(self.write("dup.json", duplicate), "duplicate")
        nan = '{"submission_id":"a","scores":{"correctness":NaN}}'
        self.assert_clean_failure(self.write("nan.json", nan), "not allowed")

    def test_contract_violation_is_reported_not_raised(self) -> None:
        self.assert_clean_failure(self.write("list.json", "[]"), "must be a JSON object")

    def test_oversized_input_is_rejected_before_parsing(self) -> None:
        big = self.write("big.json", b" " * (MAX_INPUT_BYTES + 1))
        self.assert_clean_failure(big, "larger than")
        body = json.dumps(VALID).encode()
        exactly = self.write("exact.json", body + b" " * (MAX_INPUT_BYTES - len(body)))
        self.assertEqual(run_main(exactly)[0], 0)

    def test_reads_standard_input_when_path_is_dash(self) -> None:
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(VALID).encode()), encoding="utf-8")
        with mock.patch.object(sys, "stdin", stdin):
            code, out, _ = run_main("-")
        self.assertEqual((code, json.loads(out)["weighted_score"]), (0, 100.0))

    def test_empty_standard_input_is_a_clean_error(self) -> None:
        stdin = io.TextIOWrapper(io.BytesIO(b""), encoding="utf-8")
        with mock.patch.object(sys, "stdin", stdin):
            code, _, err = run_main("-")
        self.assertEqual(code, 2)
        self.assertIn("invalid JSON", err)

    def test_version_and_usage_errors(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn(__version__, out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main([])
        self.assertEqual(raised.exception.code, 2)

    def test_closed_stdout_pipe_is_not_an_error(self) -> None:
        class ClosedPipe(io.StringIO):
            def write(self, text: str) -> int:
                raise BrokenPipeError

        with contextlib.redirect_stdout(ClosedPipe()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(SAMPLE)]), 0)


class SubprocessTests(unittest.TestCase):
    """Exercise the real entry point (`python -m review_bench`) end to end."""

    def run_module(self, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        return subprocess.run(
            [sys.executable, "-m", "review_bench", *args],
            input=stdin, capture_output=True, env=env, cwd=ROOT, timeout=60, check=False,
        )

    def test_success(self) -> None:
        proc = self.run_module(str(SAMPLE))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(json.loads(proc.stdout)["outcome"], "acceptable")

    def test_failure_exit_code_and_no_traceback(self) -> None:
        proc = self.run_module("does-not-exist.json")
        self.assertEqual(proc.returncode, 2)
        self.assertTrue(proc.stderr.startswith(b"error: "))
        self.assertNotIn(b"Traceback", proc.stderr)

    def test_stdin(self) -> None:
        proc = self.run_module("-", stdin=json.dumps(VALID).encode())
        self.assertEqual((proc.returncode, json.loads(proc.stdout)["weighted_score"]), (0, 100.0))

    def test_head_closing_the_pipe_does_not_dump_a_traceback(self) -> None:
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        proc = subprocess.Popen(
            [sys.executable, "-m", "review_bench", str(SAMPLE)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=ROOT,
        )
        assert proc.stdout is not None and proc.stderr is not None
        proc.stdout.close()  # reader goes away immediately
        stderr = proc.stderr.read()
        proc.stderr.close()
        proc.wait(timeout=60)
        self.assertNotIn(b"Traceback", stderr)


if __name__ == "__main__":
    unittest.main()
