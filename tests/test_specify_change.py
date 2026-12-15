"""The specify-change skill: its format, its rules, its installation and the lifecycle page."""

import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import HarnessCase, run_factory  # noqa: E402

from soc_factory import harnesses, lockfile, paths, render  # noqa: E402

SOURCE = paths.ROOT / "assets/skills/specify-change/SKILL.md"


class FormatTests(unittest.TestCase):
    def test_header_name_and_size(self):
        text = SOURCE.read_text(encoding="utf-8")
        head = dict(line.split(": ", 1) for line in text.split("---")[1].strip().split("\n"))
        self.assertEqual(sorted(head), ["description", "name"])
        self.assertEqual(head["name"], "specify-change")
        self.assertLessEqual(len(head["description"]), 1024)
        self.assertLessEqual(len(text.split("\n")), 80)

    def test_it_keeps_the_rules(self):
        flat = " ".join(SOURCE.read_text(encoding="utf-8").split())
        for rule in (
            "writes no code and no file",
            "at most 5 questions",
            "Never fill it in yourself",
            "what must **not** happen",
            "fake values",
            "Only a person's answer to the specification you showed is a yes",
            "follow `plan-change`",
        ):
            self.assertIn(rule, flat)


class InstallTests(HarnessCase):
    def test_9_every_agent_with_plan_change_gets_it(self):
        for tool, folder in harnesses.SKILL_DIRS.items():
            target = self.repo(tool)
            self.assertEqual(
                (target / folder / "specify-change/SKILL.md").read_bytes(), SOURCE.read_bytes(), tool
            )
        self.assertNotIn("specify-change", " ".join(render.render({"tool": "genie-code", "no_ci": True})))

    def test_10_update_adds_it_to_an_existing_installation(self):
        target = self.repo("codex")
        rel = harnesses.SKILL_DIRS["codex"] + "/specify-change/SKILL.md"
        lock_path = target / lockfile.LOCK_PATH
        lock = json.loads(lock_path.read_text())
        del lock["files"][rel]  # as an install made before the skill existed
        lock_path.write_text(json.dumps(lock))
        (target / rel).unlink()
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertTrue((target / rel).is_file())

    def test_10_a_repository_can_opt_out(self):
        target = self.repo("claude-code", "--without", "specify-change")
        self.assertFalse((target / ".claude/skills/specify-change").exists())
        self.assertTrue((target / ".claude/skills/plan-change/SKILL.md").is_file())
        run_factory("update", "--target", str(target))
        self.assertFalse((target / ".claude/skills/specify-change").exists())


class LifecycleTests(unittest.TestCase):
    def test_11_step_2_is_asked_not_enforced(self):
        text = (paths.ROOT / "docs/lifecycle.md").read_text(encoding="utf-8")
        row = re.search(r"(?m)^\| 2\. Specify .*$", text).group(0)
        cells = [cell.strip() for cell in row.split("|")]
        self.assertIn("specify-change", cells[3])
        self.assertEqual(cells[4], "Asked")


if __name__ == "__main__":
    unittest.main()
