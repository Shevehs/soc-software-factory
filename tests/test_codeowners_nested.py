"""Agent instructions and settings belong to the security owners at any depth, not only at the top level."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_protected_tests as protected  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import installer, render  # noqa: E402

SECURITY = ["@acme/security-owners"]


def rules(tool):
    text = render.codeowners_text({"codeowners_org": "acme"}, tool)
    return text, protected.parse_codeowners(text)


class NestedRuleFilesTests(unittest.TestCase):
    def assert_security(self, tool, paths):
        parsed = rules(tool)[1]
        for path in paths:
            self.assertEqual(protected.owners_for(path, parsed), SECURITY, "%s: %s" % (tool, path))

    def test_nested_claude_files_belong_to_the_security_owners(self):
        self.assert_security("claude-code", ["sub/AGENTS.md", "a/b/CLAUDE.md", "sub/.claude/settings.json"])

    def test_they_win_over_the_test_owners(self):
        self.assert_security("claude-code", ["tests/AGENTS.md", "tests/.claude/agents/x.md"])

    def test_other_coding_agents_get_no_claude_line(self):
        for tool in ("codex", "copilot", "genie-code"):
            self.assertNotIn("CLAUDE.md", rules(tool)[0], tool)
            self.assert_security(tool, ["sub/AGENTS.md"])
        self.assert_security("codex", ["sub/.agents/skills/x/SKILL.md"])

    def test_top_level_and_ordinary_files_are_owned_as_before(self):
        self.assert_security("claude-code", ["AGENTS.md", "CLAUDE.md", ".claude/settings.json"])
        parsed = rules("claude-code")[1]
        self.assertEqual(protected.owners_for("tests/test_a.py", parsed), ["@acme/test-owners"])
        self.assertEqual(protected.owners_for("src/agents.py", parsed), [])
        self.assertEqual(protected.owners_for("docs/MY_AGENTS.md", parsed), [])

    def test_an_update_brings_the_lines_and_keeps_an_edited_file(self):
        new = rules("codex")[0]
        old = "\n".join(line for line in new.split("\n") if not line.startswith("**/"))
        path = ".github/CODEOWNERS"
        for edited in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp).resolve()
                locked = installer.sync(target, {path: old}, {}, False, lambda line: None)[0]
                if edited:
                    (target / path).write_text(old + "/extra @acme/other\n")
                installer.sync(target, {path: new}, locked, False, lambda line: None)
                self.assertEqual("**/AGENTS.md" in (target / path).read_text(), not edited)
                self.assertEqual((target / (path + ".factory-new")).exists(), edited)

    def test_this_repository_names_an_owner_for_its_sub_agents(self):
        parsed = protected.parse_codeowners((ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))
        self.assertTrue(protected.owners_for("assets/agents/review-change.md", parsed))


if __name__ == "__main__":
    unittest.main()
