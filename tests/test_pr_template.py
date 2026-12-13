"""This repository uses the pull request template it installs in others."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PullRequestTemplateTests(unittest.TestCase):
    def test_this_repository_uses_the_installed_template(self):
        ours = ROOT / ".github/pull_request_template.md"
        installed = ROOT / "assets/templates/pull_request_template.md"
        self.assertEqual(ours.read_bytes(), installed.read_bytes())


if __name__ == "__main__":
    unittest.main()
