"""Which skills the installer ships: found from their folders, and each one listed in the registry."""

import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import factory  # noqa: E402
from test_claude_harness import HarnessCase  # noqa: E402


class DiscoveryTests(unittest.TestCase):
    def copy_of_the_sources(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        for folder in ("assets", "harnesses"):
            shutil.copytree(factory.ROOT / folder, root / folder)
        return root

    def test_1_a_new_skill_folder_is_installed(self):
        root = self.copy_of_the_sources()
        (root / "assets/skills/demo").mkdir()
        (root / "assets/skills/demo/SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n")
        (root / "assets/skills/draft-without-skill-file").mkdir()
        with mock.patch.object(factory, "ROOT", root):
            files = factory.render({"tool": "codex", "no_ci": True})
        self.assertIn(factory.SKILL_DIRS["codex"] + "/demo/SKILL.md", files)
        self.assertNotIn("draft-without-skill-file", " ".join(files))

    def test_3_every_shipped_skill_is_in_the_registry(self):
        rows = (factory.ROOT / "assets/STATUS.md").read_text().split("\n")
        for skill in factory.installed_skills():
            listed = [r for r in rows if r.startswith("| `%s` | skill |" % skill)]
            self.assertEqual(len(listed), 1, "add %s to assets/STATUS.md" % skill)


class SetupSkillTests(HarnessCase):
    def test_2_the_setup_skill_stays_in_the_factory_clone(self):
        self.assertNotIn("factory-setup", factory.installed_skills())
        for tool, folder in factory.SKILL_DIRS.items():
            target = self.repo(tool)
            self.assertFalse((target / folder / "factory-setup").exists(), tool)


if __name__ == "__main__":
    unittest.main()
