"""`/soc-factory setup` says what would block the repository before the installation is pushed."""

import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "assets/skills/soc-factory/SKILL.md"


class SetupAssessmentTests(unittest.TestCase):
    def setUp(self):
        text = SKILL.read_text(encoding="utf-8")
        self.setup = " ".join(re.search(r"(?s)## setup.*?(?=\n## )", text).group(0).split())

    def test_the_assessment_comes_before_the_push(self):
        self.assertLess(self.setup.index("what would block"), self.setup.index("push the branch"))

    def test_it_covers_what_the_checks_look_at(self):
        for word in ("tests", "lint", "secret", "Unicode", "CODEOWNERS", "AGENTS.md", "--no-tests"):
            self.assertIn(word, self.setup)

    def test_it_asks_before_running_or_changing_anything_of_the_repository(self):
        self.assertIn("Run the repository's own tests or linter only after a yes", self.setup)
        self.assertIn("Change nothing without a yes", self.setup)
        self.assertIn("never print a secret's value", self.setup)
        self.assertIn("pushing this history uploads it", self.setup)


if __name__ == "__main__":
    unittest.main()
