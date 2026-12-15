"""The installed AGENTS.md asks for review-change before a pull request."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import factory  # noqa: E402

NAME = "review-change"
CONDITION = "If your coding agent has a `%s` sub-agent" % NAME


def rule(text):
    """The rule that names the sub-agent, unwrapped to one line."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if CONDITION in line)
    end = start + 1
    while end < len(lines) and lines[end].startswith("  "):
        end += 1
    return " ".join(line.strip() for line in lines[start:end])


class ReviewBeforePullRequestTests(unittest.TestCase):
    def test_a_new_install_asks_for_the_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            self.assertEqual(factory.main(["install", "--tool", "claude-code", "--target", str(target)]), 0)
            text = (target / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("before you open or update a pull request", rule(text))
            self.assertIn("show its answer", rule(text))

    def test_the_named_sub_agent_is_shipped(self):
        self.assertTrue((ROOT / "assets/agents" / (NAME + ".md")).is_file())

    def test_the_rule_applies_only_where_the_sub_agent_exists(self):
        text = (ROOT / "assets/templates/AGENTS.md.template").read_text(encoding="utf-8")
        self.assertTrue(rule(text).startswith("- " + CONDITION + ","))
        self.assertIn("Without that sub-agent this rule does not apply", rule(text))


if __name__ == "__main__":
    unittest.main()
