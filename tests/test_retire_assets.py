"""A skill or sub-agent no longer shipped, or opted out of, leaves the repository unless it was edited."""

import json
import os
import sys
import tempfile
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import HarnessCase, run_factory  # noqa: E402

from soc_factory import harnesses, integrity  # noqa: E402

SKILL = ".claude/skills/plan-change/SKILL.md"
AGENT = ".claude/agents/review-change.md"


def locked(target):
    return json.loads((target / ".factory/lock.json").read_text())["files"]


def retired():
    """The factory as it would be once it ships neither plan-change nor review-change."""
    skills = [name for name in harnesses.installed_skills() if name != "plan-change"]
    return (
        mock.patch.object(harnesses, "installed_skills", lambda: skills),
        mock.patch.object(harnesses, "installed_agents", lambda: []),
    )


class RetiredAssetTests(HarnessCase):
    def update(self, target, *extra, without_them=True):
        args = ("update", "--target", str(target), *extra)
        if not without_them:
            return run_factory(*args)
        first, second = retired()
        with first, second:
            return run_factory(*args)

    def test_an_unedited_retired_asset_is_removed(self):
        target = self.repo()
        rc, out = self.update(target)
        self.assertEqual(rc, 0, out)
        for rel in (SKILL, AGENT):
            self.assertFalse((target / rel).exists(), rel)
            self.assertNotIn(rel, locked(target))
        self.assertFalse((target / SKILL).parent.exists())

    def test_an_edited_retired_asset_is_kept_and_reported(self):
        target = self.repo()
        (target / AGENT).write_text("ours\n")
        rc, out = self.update(target)
        self.assertEqual(rc, 0, out)
        self.assertEqual((target / AGENT).read_text(), "ours\n")
        self.assertIn("kept     %s" % AGENT, out)
        self.assertNotIn(AGENT, locked(target))

    def test_an_already_deleted_retired_asset_is_forgotten(self):
        target = self.repo()
        (target / AGENT).unlink()
        rc, out = self.update(target)
        self.assertEqual(rc, 0, out)
        self.assertNotIn(AGENT, locked(target))

    def test_a_dry_run_removes_nothing(self):
        target = self.repo()
        before = locked(target)
        rc, out = self.update(target, "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertTrue((target / AGENT).is_file() and (target / SKILL).is_file())
        self.assertEqual(locked(target), before)

    def test_nothing_outside_the_repository_is_deleted(self):
        target = self.repo()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        other = Path(outside.name) / "review-change.md"
        other.write_bytes((target / AGENT).read_bytes())  # same bytes: only the link protects it
        (target / AGENT).unlink()
        (target / AGENT).parent.rmdir()
        os.symlink(outside.name, str(target / AGENT).rsplit("/", 1)[0])
        rc, out = self.update(target)
        self.assertEqual(rc, 0, out)
        self.assertTrue(other.is_file())

    def test_a_file_that_is_no_asset_is_never_removed(self):
        target = self.repo()
        lock_path = target / ".factory/lock.json"
        lock = json.loads(lock_path.read_text())
        (target / "mine.txt").write_text("x")
        lock["files"]["mine.txt"] = integrity.file_digest(target / "mine.txt")
        lock_path.write_text(json.dumps(lock))
        rc, out = self.update(target, without_them=False)
        self.assertEqual(rc, 0, out)
        self.assertTrue((target / "mine.txt").is_file())


class OptOutTests(HarnessCase):
    def doctor(self, target):
        return run_factory("doctor", "--target", str(target))

    def test_an_opted_out_asset_is_not_installed_and_doctor_does_not_miss_it(self):
        target = self.repo("claude-code", "--without", "review-change", "--without", "plan-change")
        for rel in (SKILL, AGENT):
            self.assertFalse((target / rel).exists(), rel)
        rc, out = self.doctor(target)
        self.assertEqual(rc, self.doctor(self.repo())[0], out)
        self.assertNotIn("review-change", out)
        self.assertNotIn("plan-change", out)

    def test_opting_out_later_removes_the_file_and_is_remembered(self):
        target = self.repo()
        rc, out = run_factory("update", "--target", str(target), "--without", "review-change")
        self.assertEqual(rc, 0, out)
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertFalse((target / AGENT).exists())
        self.assertTrue((target / SKILL).is_file())

    def test_only_skills_and_sub_agents_can_be_opted_out(self):
        for name in ("guard", ".claude/hooks/guard.py", "AGENTS.md", "factory-setup", "no-such-asset"):
            target = self.repo("claude-code", "--without", name, code=1)
            self.assertFalse((target / ".factory").exists(), name)
        target = self.repo()
        rc, out = run_factory("update", "--target", str(target), "--without", "no-such-asset")
        self.assertEqual(rc, 1, out)

    def test_a_mistyped_list_in_the_lock_file_is_refused(self):
        for value in ("review-change", 5, [1]):
            target = self.repo()
            lock_path = target / ".factory/lock.json"
            lock = json.loads(lock_path.read_text())
            lock["params"]["without"] = value
            lock_path.write_text(json.dumps(lock))
            for extra in ((), ("--without", "plan-change")):
                rc, out = run_factory("update", "--target", str(target), *extra)
                self.assertEqual(rc, 1, out)
                self.assertIn("must be a list of names", out)
            self.assertEqual(json.loads(lock_path.read_text())["params"]["without"], value)
