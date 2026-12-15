"""Which skills the installer ships: found from their folders."""

import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import HarnessCase  # noqa: E402

from soc_factory import harnesses, paths, render  # noqa: E402


class DiscoveryTests(unittest.TestCase):
    def copy_of_the_sources(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        for folder in ("assets", "harnesses"):
            shutil.copytree(paths.ROOT / folder, root / folder)
        return root

    def test_1_a_new_skill_folder_is_installed(self):
        root = self.copy_of_the_sources()
        (root / "assets/skills/demo").mkdir()
        (root / "assets/skills/demo/SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n")
        (root / "assets/skills/draft-without-skill-file").mkdir()
        with mock.patch.object(paths, "ROOT", root):
            files = render.render({"tool": "codex", "no_ci": True})
        self.assertIn(harnesses.SKILL_DIRS["codex"] + "/demo/SKILL.md", files)
        self.assertNotIn("draft-without-skill-file", " ".join(files))


class SetupSkillTests(HarnessCase):
    def test_2_the_setup_skill_stays_in_the_factory_clone(self):
        self.assertNotIn("factory-setup", harnesses.installed_skills())
        for tool, folder in harnesses.SKILL_DIRS.items():
            target = self.repo(tool)
            self.assertFalse((target / folder / "factory-setup").exists(), tool)


if __name__ == "__main__":
    unittest.main()
