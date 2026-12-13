"""The plan-change skill (ADR 0006, step 2): its format, its installation and its registration."""

import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import factory  # noqa: E402
from test_claude_harness import HarnessCase, run_factory  # noqa: E402

SOURCE = factory.ROOT / "assets/skills/plan-change/SKILL.md"


class FormatTests(unittest.TestCase):
    def test_6_header_name_and_size(self):
        text = SOURCE.read_text()
        self.assertTrue(text.startswith("---\n"))
        head = dict(line.split(": ", 1) for line in text.split("---")[1].strip().split("\n"))
        self.assertEqual(sorted(head), ["description", "name"])
        self.assertEqual(head["name"], SOURCE.parent.name)
        self.assertLessEqual(len(head["description"]), 1024)
        self.assertLessEqual(len(text.split("\n")), 80)

    def test_8_the_registry_lists_it(self):
        rows = (factory.ROOT / "assets/STATUS.md").read_text().split("\n")
        row = [r for r in rows if re.match(r"\| `plan-change` \|", r)]
        self.assertEqual(len(row), 1)
        self.assertRegex(row[0], r"\| (Candidate|Experimental|Proven|Standard) \|")


class InstallTests(HarnessCase):
    def test_7_installed_where_each_agent_reads_it_and_owned(self):
        for tool, folder in factory.SKILL_DIRS.items():
            target = self.repo(tool)
            rel = folder + "/plan-change/SKILL.md"
            self.assertEqual((target / rel).read_text(), SOURCE.read_text(), tool)
            owners = (target / ".github/CODEOWNERS").read_text()
            self.assertIn("\n/%s/" % rel.split("/")[0], owners, tool)

    def test_7_update_installs_it_and_doctor_reports_it_missing(self):
        target = self.repo("codex")
        rel = factory.SKILL_DIRS["codex"] + "/plan-change/SKILL.md"
        lock_path = target / factory.LOCK_PATH
        lock = json.loads(lock_path.read_text())
        del lock["files"][rel]  # as an install made before the skill existed
        lock_path.write_text(json.dumps(lock))
        (target / rel).unlink()
        rc, out = run_factory("doctor", "--target", str(target))
        self.assertEqual(rc, 1, out)
        self.assertIn("plan-change", out)
        run_factory("update", "--target", str(target))
        self.assertTrue((target / rel).is_file())
        (target / rel).unlink()
        rc, out = run_factory("doctor", "--target", str(target))
        self.assertEqual(rc, 1, out)
        self.assertIn("installed files are missing", out)


if __name__ == "__main__":
    unittest.main()
