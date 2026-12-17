"""The cases step: run by the workflow at the standard level, reporting until strict (ADR 0010)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import copies, paths, render  # noqa: E402

BASE = {"tool": "codex", "factory_repo": "acme/factory", "sha": "a" * 40}
ACTION = paths.ROOT / ".github/actions/cases/action.yml"


def run_block():
    """The shell of the action's step, as GitHub Actions runs it."""
    text = ACTION.read_text()
    body = text[text.index("      run: |\n") + len("      run: |\n") :]
    return "".join(line[8:] + "\n" for line in body.splitlines())


class CaseStepTests(unittest.TestCase):
    def test_1_the_standard_level_runs_it_after_the_protected_tests(self):
        text = render.render(BASE)[copies.WORKFLOW_PATH]
        step = "      - uses: acme/factory/.github/actions/cases@%s" % ("a" * 40)
        self.assertIn(step, text)
        self.assertLess(text.index("/actions/protected-tests@"), text.index(step))
        self.assertNotIn("          strict:", text)  # reports only (ADR 0010, decision 3)

    def test_2_the_starter_level_does_not(self):
        files = render.render({**BASE, "level": "starter", "vendor": True})
        self.assertNotIn("/actions/cases", files[copies.WORKFLOW_PATH])
        self.assertNotIn("# cases (ADR 0010)", files[copies.WORKFLOW_PATH])  # nor its note
        self.assertNotIn(".github/scripts/check_cases.py", files)

    def test_3_a_copied_install_copies_the_action_and_the_check(self):
        files = render.render({**BASE, "vendor": True})
        self.assertIn(".github/factory/actions/cases/action.yml", files)
        self.assertIn(".github/scripts/check_cases.py", files)
        self.assertIn("      - uses: ./.github/factory/actions/cases", files[copies.WORKFLOW_PATH])

    def test_4_this_repository_runs_it_too(self):
        ci = (paths.ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("uses: ./.github/actions/cases", ci)


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class CaseActionShellTests(unittest.TestCase):
    """The action's shell with a real check on a real repository."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        for args in (
            ("init", "-q", "-b", "main"),
            ("config", "user.email", "t@example.com"),
            ("config", "user.name", "t"),
        ):
            self.git(*args)
        self.git("commit", "-q", "--allow-empty", "-m", "start")
        self.base = self.git("rev-parse", "HEAD").strip()
        (self.repo / "x.yml").write_text("a: 1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: x\n\nFactory-Assisted: none\nChange-Class: C3")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=str(self.repo), capture_output=True, text=True, check=True
        ).stdout

    def run_step(self, **env):
        values = {
            "BASE": self.base,
            "HEAD": "HEAD",
            "STRICT": "false",
            "SCRIPT": str(paths.ROOT / "scripts/check_cases.py"),
            **env,
        }
        done = subprocess.run(
            ["bash", "-e", "-c", run_block()],
            cwd=str(self.repo),
            env={**os.environ, **values},
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def test_5_reports_without_failing_by_default(self):
        rc, out = self.run_step()
        self.assertEqual(rc, 0, out)
        self.assertIn("warning: a commit declares Change-Class: C3", out)

    def test_6_strict_fails(self):
        rc, out = self.run_step(STRICT="true")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: a commit declares Change-Class: C3", out)

    def test_7_a_bad_strict_value_or_no_base_fails(self):
        rc, out = self.run_step(STRICT="yes")
        self.assertEqual(rc, 1, out)
        self.assertIn('strict must be "true" or "false"', out)
        rc, out = self.run_step(BASE="")
        self.assertEqual(rc, 1, out)
        self.assertIn("cases: no base or head to compare", out)


if __name__ == "__main__":
    unittest.main()
