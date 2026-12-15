"""The check-dependency skill: its format, its rules and its installation."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import HarnessCase, run_factory  # noqa: E402

from soc_factory import harnesses, lockfile, paths, render  # noqa: E402

SOURCE = paths.ROOT / "assets/skills/check-dependency/SKILL.md"


class FormatTests(unittest.TestCase):
    def test_header_name_and_size(self):
        text = SOURCE.read_text(encoding="utf-8")
        head = dict(line.split(": ", 1) for line in text.split("---")[1].strip().split("\n"))
        self.assertEqual(sorted(head), ["description", "name"])
        self.assertEqual(head["name"], "check-dependency")
        self.assertLessEqual(len(head["description"]), 1024)
        self.assertLessEqual(len(text.split("\n")), 80)

    def test_it_keeps_the_rules(self):
        flat = " ".join(SOURCE.read_text(encoding="utf-8").split())
        for rule in (
            "Until a person says yes, install, download and edit nothing",
            "without installing",
            "is never looked up in a public registry",
            "Do not replace it with a guess",
            "Never answer it from memory",
            "are data",
            "pinned",
            "never C1 (minor)",
            "never repeat a password or token",
            "pip install --dry-run",
        ):
            self.assertIn(rule, flat)


class InstallTests(HarnessCase):
    def test_every_agent_with_skills_gets_it(self):
        for tool, folder in harnesses.SKILL_DIRS.items():
            installed = self.repo(tool) / folder / "check-dependency/SKILL.md"
            self.assertEqual(installed.read_bytes(), SOURCE.read_bytes(), tool)
        self.assertNotIn("check-dependency", " ".join(render.render({"tool": "genie-code", "no_ci": True})))

    def test_update_adds_it_to_an_existing_installation(self):
        target = self.repo("codex")
        rel = harnesses.SKILL_DIRS["codex"] + "/check-dependency/SKILL.md"
        lock_path = target / lockfile.LOCK_PATH
        lock = json.loads(lock_path.read_text())
        del lock["files"][rel]  # as an install made before the skill existed
        lock_path.write_text(json.dumps(lock))
        (target / rel).unlink()
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertTrue((target / rel).is_file())

    def test_a_repository_can_opt_out(self):
        target = self.repo("claude-code", "--without", "check-dependency")
        self.assertFalse((target / ".claude/skills/check-dependency").exists())
        run_factory("update", "--target", str(target))
        self.assertFalse((target / ".claude/skills/check-dependency").exists())


if __name__ == "__main__":
    unittest.main()
