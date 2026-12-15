"""The sub-agents the installer ships: found in assets/agents, for Claude Code only, and read-only."""

import os
import re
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

from soc_factory import installer, paths, render  # noqa: E402

INSTALLED = ".claude/agents/review-change.md"
READ_ONLY = {"Read", "Grep", "Glob"}


def source_agents():
    return sorted(p for p in (paths.ROOT / "assets/agents").glob("*.md") if p.name != "README.md")


def header(path):
    """The `key: value` lines between the two `---` that open a sub-agent file."""
    block = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    if not block:
        return {}
    return dict((line.split(":", 1) + [""])[:2] for line in block.group(1).split("\n"))


class InstalledSubAgentTests(HarnessCase):
    def test_1_claude_code_gets_the_sub_agent_as_written(self):
        target = self.repo("claude-code")
        source = paths.ROOT / "assets/agents/review-change.md"
        self.assertEqual((target / INSTALLED).read_bytes(), source.read_bytes())

    def test_2_other_agents_get_no_sub_agent(self):
        for tool in ("codex", "genie-code"):
            files = render.render({"tool": tool, "no_ci": True})
            self.assertNotIn("review-change", " ".join(files), tool)

    def test_6_a_repository_keeps_its_own_sub_agent(self):
        files = {INSTALLED: "ours\n"}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve()
            (target / ".claude/agents").mkdir(parents=True)
            (target / INSTALLED).write_text("theirs\n")
            installer.sync(target, files, {}, False, lambda line: None)
            self.assertEqual((target / INSTALLED).read_text(), "theirs\n")
            self.assertEqual((target / (INSTALLED + ".factory-new")).read_text(), "ours\n")


class SubAgentSourceTests(unittest.TestCase):
    def test_3_no_sub_agent_can_write_or_run(self):
        self.assertTrue(source_agents())
        for path in source_agents():
            tools = {t.strip() for t in header(path).get("tools", "").split(",") if t.strip()}
            self.assertLessEqual(tools, READ_ONLY, path.name)

    def test_4_each_sub_agent_names_itself_and_lists_its_tools(self):
        for path in source_agents():
            fields = header(path)
            # other keys can widen what a sub-agent does (memory turns on writing, hooks run commands)
            self.assertLessEqual(set(fields), {"name", "description", "tools", "model"}, path.name)
            self.assertEqual(fields.get("name", "").strip(), path.stem, path.name)
            self.assertTrue(fields.get("description", "").strip(), path.name)
            # without a tools line, Claude Code gives a sub-agent every tool
            self.assertTrue(fields.get("tools", "").strip(), path.name)

    def test_5_a_new_file_is_installed_and_the_readme_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for folder in ("assets", "guardrails", "harnesses"):
                shutil.copytree(paths.ROOT / folder, root / folder)
            (root / "assets/agents/demo.md").write_text("---\nname: demo\ndescription: d\ntools: Read\n---\n")
            with mock.patch.object(paths, "ROOT", root):
                files = render.render({"tool": "claude-code", "no_ci": True})
        self.assertIn(".claude/agents/demo.md", files)
        self.assertNotIn(".claude/agents/README.md", files)


if __name__ == "__main__":
    unittest.main()
