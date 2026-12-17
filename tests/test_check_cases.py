"""check_cases.py: the validated test cases of a pull request against its tests (ADR 0010)."""

import inspect
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_cases as cc  # noqa: E402
import check_protected_tests as pt  # noqa: E402
import check_trailers as tr  # noqa: E402

NAME = "2026-12-17-scan-exceptions"
CASE_FILE = "docs/cases/%s.md" % NAME
GOOD = """# Scan exceptions

Change-Class: C3
Approved by: @alice, 2026-12-17

## Cases

1. An expired entry is a warning.
  Scenario: given an entry that expired yesterday, the scan fails on the finding.
2. A wrong date fails.
3. The summary lists unused entries (manual)
"""
TEST = "# case: %s#1\n# case: %s#2\ndef test_x():\n    pass\n" % (NAME, NAME)


def trailers(change_class="C3"):
    return "\n\nFactory-Assisted: agent/D2\nChange-Class: %s\n" % change_class


class ParseTests(unittest.TestCase):
    def test_a_good_file(self):
        found = cc.parse_cases(GOOD)
        self.assertEqual(found["problems"], [])
        self.assertEqual(found["class"], "C3")
        self.assertEqual(sorted(found["cases"]), [1, 2, 3])
        section, text = found["cases"][1]
        self.assertEqual(section, "cases")
        self.assertIn("Scenario: given an entry", text)  # an indented line belongs to its case
        self.assertEqual(found["manual"], {3})

    def test_missing_lines_and_placeholders(self):
        text = GOOD.replace("Change-Class: C3\n", "").replace(
            "@alice, 2026-12-17", "<handle or role>, <date>"
        )
        problems = cc.parse_cases(text)["problems"]
        self.assertIn("no Change-Class: line", problems)
        self.assertIn("no Approved by: line", problems)

    def test_numbers_run_on_with_no_gap_or_repeat(self):
        for numbers in ("1. a\n3. b\n", "1. a\n1. b\n", "2. a\n"):
            with self.subTest(numbers=numbers):
                text = GOOD[: GOOD.index("1. ")] + numbers
                self.assertTrue(any("numbers" in p for p in cc.parse_cases(text)["problems"]))
        text = GOOD + "\n## Added after approval\n\n4. Later.\n"
        found = cc.parse_cases(text)
        self.assertEqual(found["problems"], [])
        self.assertEqual(found["cases"][4], ("added", "Later."))

    def test_no_case(self):
        self.assertIn(
            "no case under ## Cases or ## Added after approval",
            cc.parse_cases("Change-Class: C3\nApproved by: @a, x\n")["problems"],
        )

    def test_a_numbered_line_outside_the_sections_is_not_a_case(self):
        found = cc.parse_cases("1. intro\n\n" + GOOD + "\n## Notes\n\n9. not a case\n")
        self.assertEqual(sorted(found["cases"]), [1, 2, 3])

    def test_a_manual_case_with_a_scenario(self):
        text = GOOD.replace(
            "3. The summary lists unused entries (manual)",
            "3. The summary lists unused entries (manual)\n"
            "   Scenario: run it, read the summary.\n"
            "  # not a heading",
        )
        found = cc.parse_cases(text)
        self.assertEqual(found["manual"], {3})
        self.assertIn("# not a heading", found["cases"][3][1])  # an indented `#` line is text
        old = cc.parse_cases(text)
        new = cc.parse_cases(text.replace(" (manual)\n", "\n"))
        self.assertEqual(cc.changes(old, new), ["case 3 was (manual) added or removed"])

    def test_headings_in_any_letter_case_and_cases_only_added(self):
        found = cc.parse_cases(GOOD.replace("## Cases", "## CASES"))
        self.assertEqual(sorted(found["cases"]), [1, 2, 3])
        only_added = GOOD[: GOOD.index("## Cases")] + "## Added After Approval\n\n1. Later.\n"
        self.assertEqual(cc.parse_cases(only_added)["problems"], [])

    def test_changes_since_the_first_version(self):
        old = cc.parse_cases(GOOD)
        new = cc.parse_cases(
            GOOD.replace("2. A wrong date fails.", "2. ~~A wrong date fails.~~").replace(
                "3. The summary lists unused entries (manual)", "3. The summary lists unused entries"
            )
        )
        self.assertEqual(
            cc.changes(old, new), ["case 2 was struck through", "case 3 was (manual) added or removed"]
        )
        reflowed = cc.parse_cases(GOOD.replace("  Scenario: given", "  Scenario:   given"))
        self.assertEqual(cc.changes(old, reflowed), [])  # blanks are collapsed
        self.assertEqual(
            cc.changes(old, cc.parse_cases(GOOD.replace("3. The", "3. A"))), ["case 3 was reworded"]
        )


class TestFileTests(unittest.TestCase):
    def test_the_same_list_as_the_protected_tests_check(self):
        self.assertEqual(cc.TEST_PATTERNS, pt.DEFAULT_TEST_PATTERNS)
        paths = [
            "tests/a.py",
            "src/tests/b.py",
            "pkg/test_x.py",
            "web/a.spec.js",
            "x_test.go",
            "docs/cases/a.md",
        ]
        paths += ["src/app.py", "docs/testing.md", "conftest.py", "spec/a.rb", "FooTest.java", "README.md"]
        for path in paths:
            self.assertEqual(cc.is_test_file(path), pt.is_test_file(path), path)

    def test_the_copied_matcher_is_the_same_code(self):
        def body(function):  # the code without its docstring
            lines = inspect.getsource(function).splitlines()
            end = next(i for i, line in enumerate(lines) if line.rstrip().endswith('"""') and i > 0)
            return lines[end + 1 :]

        self.assertEqual(body(cc.pattern_to_regex), body(pt.pattern_to_regex))
        keys = "(factory-assisted|change-class|ticket)"
        self.assertEqual(cc.CLASS_LINE_RE.pattern, tr.FACTORY_LINE_RE.pattern.replace(keys, "change-class"))
        self.assertEqual(cc.CLASS_LINE_RE.flags, tr.FACTORY_LINE_RE.flags)

    def test_c3_is_read_as_the_trailer_check_reads_it(self):
        self.assertTrue(cc.declares_c3("feat: x\n\nbody\n\nchange-class:  C3 \n"))
        self.assertTrue(cc.declares_c3("feat: x\r\n\r\nChange-Class: C3\r\n"))
        self.assertFalse(cc.declares_c3("Change-Class: C3\n\nbody"))  # the subject is never a trailer
        self.assertFalse(cc.declares_c3("feat: x\n\nChange-Class: C2\n"))


class RepoTests(unittest.TestCase):
    """The whole check on a real repository: a base commit, then the pull request's commits."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write("README.md", "x\n")
        self.commit("chore: start" + trailers("C2"))
        self.base = self.git("rev-parse", "HEAD").strip()
        self.cwd = os.getcwd()
        os.chdir(str(self.repo))

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=str(self.repo), capture_output=True, text=True, check=True
        ).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def run_check(self, *extra):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cc.main(["--range", "%s..HEAD" % self.base, *extra])
        return rc, out.getvalue()

    def test_1_c3_without_a_case_file(self):
        self.write(".github/x.yml", "a: 1\n")
        self.commit("feat: x" + trailers())
        rc, out = self.run_check()
        self.assertEqual(rc, 0, out)  # report only
        self.assertIn("warning: a commit declares Change-Class: C3", out)
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: a commit declares Change-Class: C3", out)

    def test_2_a_c2_change_needs_nothing(self):
        self.write("src/a.py", "x = 1\n")
        self.commit("feat: x" + trailers("C2"))
        self.assertEqual(self.run_check("--strict"), (0, "cases: 0 to fix, fails; 0 to review\n"))

    def test_3_every_case_named_by_a_test(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", TEST)
        self.commit("feat: x" + trailers())
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 0, out)

    def test_4_a_case_no_test_names(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", "# case: %s#1\n" % NAME)
        self.write("docs/notes.md", "case: %s#2\n" % NAME)  # a document does not cover a case
        self.commit("feat: x" + trailers())
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 1)
        self.assertIn("case 2 is named by no test file", out)
        self.assertNotIn("case 3 is named", out)  # manual
        self.assertNotIn("case 1 is named", out)

    def test_5_a_test_names_a_case_that_does_not_exist(self):
        self.write(CASE_FILE, GOOD)
        gone = "case" + ": 2026-01-01-gone#1"  # built here: this file must name no missing case itself
        self.write("tests/test_scan.py", TEST + "# case: %s#9\n# %s\n" % (NAME, gone))
        self.commit("feat: x" + trailers())
        _, out = self.run_check()
        self.assertIn("names case 9 of %s, which has no such case" % NAME, out)
        self.assertIn("names 2026-01-01-gone, which is not a case file", out)

    def test_6_a_struck_through_case_needs_no_test(self):
        self.write(CASE_FILE, GOOD.replace("2. A wrong date fails.", "2. ~~A wrong date fails.~~"))
        self.write("tests/test_scan.py", "# case: %s#1\n" % NAME)
        self.commit("feat: x" + trailers())
        self.assertEqual(self.run_check("--strict")[0], 0)

    def test_7_a_bad_name(self):
        self.write("docs/cases/scan.md", GOOD)
        self.commit("feat: x" + trailers())
        _, out = self.run_check()
        self.assertIn("docs/cases/scan.md: the name must be YYYY-MM-DD-short-name.md", out)

    def test_8_a_change_since_the_first_version_is_reported_not_blocking(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", TEST)
        self.commit("feat: plan" + trailers())
        self.write(CASE_FILE, GOOD.replace("2. A wrong date fails.", "2. A wrong date is a warning."))
        self.commit("feat: code" + trailers())
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 0, out)
        self.assertIn("note: %s: case 2 was reworded since the first version" % CASE_FILE, out)
        self.assertIn("0 to fix, fails; 1 to review", out)

    def test_9_the_first_version_is_the_one_at_the_merge_base(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", TEST)
        self.commit("feat: plan" + trailers())
        self.base = self.git("rev-parse", "HEAD").strip()
        self.write(CASE_FILE, GOOD + "\n## Added after approval\n\n4. Later.\n")
        self.write("tests/test_scan.py", TEST + "# case: %s#4\n" % NAME)
        self.commit("feat: more" + trailers())
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("note:", out)  # adding a case is not a change of the approved ones

    def test_10_a_deleted_case_file_is_reported(self):
        self.write(CASE_FILE, GOOD)
        self.commit("feat: plan" + trailers())
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("rm", "-q", CASE_FILE)
        self.commit("chore: drop" + trailers("C2"))
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 0, out)
        self.assertIn("note: %s was deleted or renamed" % CASE_FILE, out)

    def test_11_a_git_error_fails_even_without_strict(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cc.main(["--range", "nope..HEAD"])
        self.assertEqual(rc, 1)
        self.assertIn("FAIL cases:", out.getvalue())

    def test_12_the_job_summary(self):
        self.write(".github/x.yml", "a: 1\n")
        self.commit("feat: x" + trailers())
        summary = self.repo.parent / ("%s-summary.md" % self.repo.name)
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        try:
            self.run_check()
        finally:
            del os.environ["GITHUB_STEP_SUMMARY"]
        text = summary.read_text()
        summary.unlink()
        self.assertTrue(text.startswith("### cases: 1 to fix, reported (strict is off); 0 to review\n"))
        self.assertIn("- warning: a commit declares Change-Class: C3", text)

    def test_14_a_deleted_case_file_a_test_still_names(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", TEST)
        self.commit("feat: plan" + trailers())
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("rm", "-q", CASE_FILE)
        self.commit("chore: drop" + trailers("C2"))
        _, out = self.run_check()
        self.assertIn("note: %s was deleted or renamed" % CASE_FILE, out)
        self.assertIn("tests/test_scan.py:1 names %s, which is not a case file" % NAME, out)

    def test_15_the_folder_readme_and_subfolders_are_not_case_files(self):
        self.write("docs/cases/README.md", "How to write a case file.\n")
        self.write("docs/cases/old/2020-01-01-x.md", "no cases\n")
        self.commit("docs: cases" + trailers("C2"))
        self.assertEqual(self.run_check("--strict")[0], 0)

    def test_16_odd_characters_in_a_test_file(self):
        self.write(CASE_FILE, GOOD)
        self.write("tests/test_scan.py", "# case: %s#1 \x0c\u2028 # case: %s#2\n" % (NAME, NAME))
        self.commit("feat: x" + trailers())
        rc, out = self.run_check("--strict")
        self.assertEqual(rc, 0, out)

    def test_13_runs_isolated_as_in_ci(self):
        self.write(".github/x.yml", "a: 1\n")
        self.commit("feat: x" + trailers())
        done = subprocess.run(
            [
                sys.executable,
                "-I",
                str(SCRIPTS / "check_cases.py"),
                "--range",
                "%s..HEAD" % self.base,
                "--strict",
            ],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
