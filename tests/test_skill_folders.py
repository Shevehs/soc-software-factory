"""A skill is installed as its whole folder, and leaves as a whole when it is dropped (ADR 0013)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import run_factory  # noqa: E402

from soc_factory import errors, harnesses, installer, paths, render  # noqa: E402

SKILL = "plan-change"
FOLDER = ".claude/skills/" + SKILL
SCRIPT = "scripts/tool/check.py"  # nested two levels, to see each empty folder go
FILES = ["SKILL.md", "reference.md", SCRIPT]  # what is installed of the copy's plan-change


def copy_of_the_sources(test):
    """The factory's shipped files in a temporary folder, with plan-change holding more than its SKILL.md."""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    root = Path(tmp.name).resolve()
    for folder in ("assets", "guardrails", "harnesses", "scripts", ".github/actions"):
        shutil.copytree(paths.ROOT / folder, root / folder)
    shutil.copy(paths.ROOT / "VERSION", root / "VERSION")
    skill = root / "assets/skills" / SKILL
    (skill / "scripts/tool").mkdir(parents=True)
    (skill / SCRIPT).write_text("print('check')\n")
    (skill / "reference.md").write_text("# Reference\n")
    (skill / ".hidden").write_text("not shipped\n")
    (skill / "scripts/__pycache__").mkdir()
    (skill / "scripts/__pycache__/check.cpython-39.pyc").write_bytes(b"\0")
    return root


def locked(target):
    return json.loads((target / ".factory/lock.json").read_text())["files"]


class SkillFilesTests(unittest.TestCase):
    def test_1_every_file_of_the_folder_is_rendered_but_the_trial_record(self):
        root = copy_of_the_sources(self)
        self.assertTrue((root / "assets/skills" / SKILL / "TRIAL.md").is_file())
        with mock.patch.object(paths, "ROOT", root):
            self.assertEqual(harnesses.skill_files(SKILL), FILES)
            for tool, folder in harnesses.SKILL_DIRS.items():
                with self.subTest(tool=tool):
                    files = render.render({"tool": tool, "no_ci": True})
                    mine = sorted(rel for rel in files if rel.startswith("%s/%s/" % (folder, SKILL)))
                    expected = [
                        "%s/%s/%s" % (folder, SKILL, rel) for rel in ("SKILL.md", "reference.md", SCRIPT)
                    ]
                    self.assertEqual(mine, expected)
                    self.assertEqual(files["%s/%s/%s" % (folder, SKILL, SCRIPT)], "print('check')\n")

    def test_2_a_link_in_the_folder_is_not_followed(self):
        root = copy_of_the_sources(self)
        outside = root / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("x\n")
        os.symlink(outside, root / "assets/skills" / SKILL / "linked")
        os.symlink(outside / "secret.txt", root / "assets/skills" / SKILL / "secret.txt")
        with mock.patch.object(paths, "ROOT", root):
            self.assertEqual(harnesses.skill_files(SKILL), FILES)

    def test_2b_a_file_that_is_not_text_is_refused_clearly(self):
        root = copy_of_the_sources(self)
        (root / "assets/skills" / SKILL / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff")
        with mock.patch.object(paths, "ROOT", root):
            with self.assertRaisesRegex(errors.FactoryError, "plan-change: logo.png is not UTF-8 text"):
                render.render({"tool": "codex", "no_ci": True})

    def test_3_every_file_under_a_skill_folder_is_an_asset(self):
        for folder in harnesses.SKILL_DIRS.values():
            with self.subTest(folder=folder):
                self.assertTrue(harnesses.is_asset("%s/%s/SKILL.md" % (folder, SKILL)))
                self.assertTrue(harnesses.is_asset("%s/%s/%s" % (folder, SKILL, SCRIPT)))
                self.assertFalse(harnesses.is_asset("%s/README.md" % folder))  # beside the skills, not in one
        self.assertFalse(harnesses.is_asset(".claude/skillset/x/SKILL.md"))

    def test_4_empty_folders_go_up_to_the_skill_folder_and_no_further(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            (target / FOLDER / "scripts/tool").mkdir(parents=True)
            installer.remove_empty_folders(target, "%s/%s" % (FOLDER, SCRIPT))
            self.assertFalse((target / FOLDER).exists())
            self.assertTrue((target / ".claude/skills").is_dir())
            (target / ".claude/agents").mkdir()
            installer.remove_empty_folders(target, ".claude/agents/review-change.md")
            self.assertFalse((target / ".claude/agents").exists())  # as before: the file's own folder
            self.assertTrue((target / ".claude").is_dir())


class SkillFolderInstallTests(unittest.TestCase):
    def setUp(self):
        self.root = copy_of_the_sources(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", "-b", "work", str(self.target)], check=True)
        rc, out = self.factory("install", "--harness", "claude-code", "--no-ci")
        self.assertEqual(rc, 0, out)

    def factory(self, *args, skills=None):
        args = (*args, "--target", str(self.target))
        with mock.patch.object(paths, "ROOT", self.root):
            if skills is None:
                return run_factory(*args)
            with mock.patch.object(harnesses, "installed_skills", lambda: skills):
                return run_factory(*args)

    def without_the_skill(self):
        return [name for name in harnesses.installed_skills() if name != SKILL]

    def test_5_the_whole_folder_is_installed_and_locked(self):
        for rel in FILES:
            self.assertTrue((self.target / FOLDER / rel).is_file(), rel)
            self.assertIn("%s/%s" % (FOLDER, rel), locked(self.target))
        for rel in ("TRIAL.md", ".hidden", "scripts/__pycache__"):
            self.assertFalse((self.target / FOLDER / rel).exists(), rel)

    def test_6_a_dropped_skill_leaves_with_all_its_folders(self):
        rc, out = self.factory("update", skills=self.without_the_skill())
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.target / FOLDER).exists(), out)
        self.assertTrue((self.target / ".claude/skills").is_dir())  # the other skills
        self.assertFalse([rel for rel in locked(self.target) if rel.startswith(FOLDER + "/")])

    def test_7_an_edited_file_and_an_added_file_stay_with_their_folders(self):
        (self.target / FOLDER / SCRIPT).write_text("ours\n")
        (self.target / FOLDER / "notes.md").write_text("ours\n")  # never in the lock
        rc, out = self.factory("update", skills=self.without_the_skill())
        self.assertEqual(rc, 0, out)
        self.assertIn("kept     %s/%s" % (FOLDER, SCRIPT), out)
        self.assertEqual((self.target / FOLDER / SCRIPT).read_text(), "ours\n")
        self.assertTrue((self.target / FOLDER / "notes.md").is_file())
        self.assertFalse((self.target / FOLDER / "SKILL.md").exists())
        self.assertFalse((self.target / FOLDER / "reference.md").exists())

    def test_8_a_file_that_leaves_the_skill_is_removed_with_its_empty_folders(self):
        shutil.rmtree(self.root / "assets/skills" / SKILL / "scripts")
        rc, out = self.factory("update")
        self.assertEqual(rc, 0, out)
        self.assertIn("remove   %s/%s" % (FOLDER, SCRIPT), out)
        self.assertFalse((self.target / FOLDER / "scripts").exists())
        self.assertTrue((self.target / FOLDER / "SKILL.md").is_file())
        self.assertNotIn("%s/%s" % (FOLDER, SCRIPT), locked(self.target))

    def test_9_a_dry_run_removes_nothing(self):
        before = locked(self.target)
        rc, out = self.factory("update", "--dry-run", skills=self.without_the_skill())
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.target / FOLDER / SCRIPT).is_file())
        self.assertEqual(locked(self.target), before)


if __name__ == "__main__":
    unittest.main()
