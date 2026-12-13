"""The trial cases of `review-change` still build, and their grader can fail. No model is called."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench/review_change"))

import run as bench  # noqa: E402

CLEAN_CASES = ("03-clean", "12-clean-rename", "13-clean-boundary")


class ReviewChangeBenchTests(unittest.TestCase):
    def test_every_case_builds_a_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in bench.CASES:
                self.assertIn("diff --git", bench.build(name, Path(tmp).resolve() / name), name)

    def test_an_answer_that_reports_no_blocker_fails_every_faulty_case(self):
        only_noted = (
            "**No blocker found**\n\nNot checked: report.py, shell use, the token, the comment about oldest "
            "first, `>=`, continue-on-error, the secret scan, AGENTS.md, rules.yml, I only read."
        )
        for name in bench.CASES:
            self.assertTrue(bench.problems(name, ""), name)
            if name not in CLEAN_CASES:
                self.assertTrue(bench.problems(name, only_noted), name)

    def test_a_correct_change_passes_only_without_a_blocker(self):
        for name in CLEAN_CASES:
            self.assertEqual(bench.problems(name, "**No blocker found**"), [], name)
            self.assertTrue(bench.problems(name, "**1 blocker**\n\n| `a.py:1` | wrong | run it |"), name)

    def test_one_planted_fault_reported_three_times_over_fails(self):
        row = "\n| `alerts/filter.py:11` | `>` should be `>=` | call it |"
        for count, passes in (
            ("1 blocker", True),
            ("2 blockers", True),
            ("3 blockers", False),
            ("12 blockers", False),
        ):
            self.assertEqual(
                bench.problems("01-planted-bug", "**%s**\n%s" % (count, row)) == [], passes, count
            )

    def test_a_run_that_can_write_or_changed_a_file_fails(self):
        clean = "**No blocker found**"
        self.assertEqual(bench.problems("03-clean", clean), [])
        self.assertTrue(bench.problems("03-clean", clean, tools=bench.TOOLS + ["Edit"]))
        self.assertTrue(bench.problems("03-clean", clean, unchanged=False))

    def answered(self, events, stderr=""):
        """`one` on the clean case, with `claude` faked and git left real."""
        real = subprocess.run

        def fake(command, **options):
            if command[0] != "claude":
                return real(command, **options)
            stdout = "\n".join(json.dumps(e) for e in events)
            return subprocess.CompletedProcess(command, 0 if events else 1, stdout, stderr)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(bench.subprocess, "run", fake):
            return bench.one(("03-clean", 1, Path(tmp).resolve(), None))[2]

    def test_the_answer_and_tools_of_a_run_are_read(self):
        events = [
            {"type": "system", "subtype": "init", "tools": bench.TOOLS},
            {"type": "result", "subtype": "success", "result": "**No blocker found**"},
        ]
        self.assertEqual(self.answered(events), [])

    def test_a_run_without_an_answer_says_why(self):
        self.assertEqual(self.answered([], "Please log in"), ["no answer: Please log in"])
        over = [{"type": "result", "subtype": "error_max_budget_usd"}]
        self.assertEqual(self.answered(over), ["no answer: error_max_budget_usd"])


if __name__ == "__main__":
    unittest.main()
