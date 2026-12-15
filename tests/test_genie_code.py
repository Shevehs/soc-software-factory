"""The Genie Code harness: AGENTS.md and the guardrails, with no skill folder."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import check_trailers  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import cli, lockfile  # noqa: E402


class GenieCodeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        rc, out = self.run_factory(
            "install", "--harness", "genie-code", "--target", str(self.repo), "--vendor", "--codeowner", "@a"
        )
        self.assertEqual(rc, 0, out)

    def run_factory(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = cli.main(list(args))
            except SystemExit as exc:
                rc = exc.code
        return rc, out.getvalue()

    def test_1_installs_agents_md_and_no_skill_or_claude_md(self):
        self.assertIn("genie-code adapter", (self.repo / "AGENTS.md").read_text())
        self.assertIn(".github/workflows/guardrails.yml", self.installed())
        for rel in self.installed():
            self.assertNotIn("SKILL.md", rel)
            self.assertNotEqual(rel, "CLAUDE.md")

    def installed(self):
        return lockfile.load_lock(self.repo)["files"]

    def test_2_a_fresh_install_has_no_problem(self):
        for command in ("verify", "doctor", "update"):
            rc, out = self.run_factory(command, "--target", str(self.repo))
            self.assertEqual(rc, 0, out)
            self.assertNotIn("FAIL", out)
            self.assertNotIn("conflict", out)

    def test_3_codeowners_protects_agents_md_and_names_no_absent_folder(self):
        text = (self.repo / ".github/CODEOWNERS").read_text()
        owned = [line.split()[0] for line in text.splitlines() if line.startswith("/")]
        self.assertIn("/AGENTS.md", owned)
        for folder in ("/CLAUDE.md", "/.claude/", "/.agents/", "/.assistant/"):
            self.assertNotIn(folder, owned)

    def test_4_setup_is_refused(self):
        rc, out = self.run_factory("setup", "--harness", "genie-code")
        self.assertEqual(rc, 2, out)
        self.assertIn("invalid choice", out)

    def test_5_the_trailer_check_accepts_it(self):
        message = "x\n\nFactory-Assisted: genie-code/D2\nChange-Class: C2\n"
        self.assertEqual(check_trailers.check_message(message, require=True), [])


if __name__ == "__main__":
    unittest.main()
