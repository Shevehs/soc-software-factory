"""The default naming conventions in the installed AGENTS.md (ADR 0006, step 1)."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import cli, harnesses, lockfile  # noqa: E402


class ConventionsTests(unittest.TestCase):
    def run_factory(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.main(list(args))
        self.assertIn(rc, (0, 2), out.getvalue())

    def install(self, tool="codex"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(target)], check=True)
        options = ("--vendor", "--codeowner", "@a")
        self.run_factory("install", "--harness", tool, "--target", str(target), *options)
        return target

    def section(self, target):
        text = (target / "AGENTS.md").read_text()
        return text.split("## Conventions and documents", 1)[1]

    def test_every_agent_gets_the_conventions(self):
        for tool in harnesses.TOOLS:
            section = self.section(self.install(tool))
            for needle in (
                "`<type>/<short-description>`",
                "`<type>: <what changes>`",
                "feat, fix, docs, test, ci, refactor, chore",
                "One change per pull request",
                "what you skipped or did not check",
            ):
                self.assertIn(needle, section, "%s: %s" % (tool, needle))

    def test_the_repository_conventions_come_first(self):
        section = self.section(self.install())
        self.assertIn("its own conventions", section)
        self.assertIn("they come first", section)

    def test_an_edited_file_is_kept_at_update(self):
        target = self.install()
        lock_path = target / lockfile.LOCK_PATH
        lock = json.loads(lock_path.read_text())
        lock["files"]["AGENTS.md"] = "0" * len(lock["files"]["AGENTS.md"])  # an older template was installed
        lock_path.write_text(json.dumps(lock))
        (target / "AGENTS.md").write_text("our own conventions\n")
        self.run_factory("update", "--target", str(target))
        self.assertEqual((target / "AGENTS.md").read_text(), "our own conventions\n")
        self.assertIn("## Conventions and documents", (target / "AGENTS.md.factory-new").read_text())


if __name__ == "__main__":
    unittest.main()
