"""The files that the lifecycle page and the README name must exist, so a rename cannot leave them stale."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("README.md", "docs/README.md", "docs/lifecycle.md")
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)#\s]+)")


class DocumentLinkTests(unittest.TestCase):
    def test_every_linked_file_exists(self):
        for page in PAGES:
            targets = LINK.findall((ROOT / page).read_text(encoding="utf-8"))
            self.assertTrue(targets, page)
            for target in targets:
                with self.subTest(page=page, target=target):
                    self.assertTrue(((ROOT / page).parent / target).exists())

    def test_the_readme_leads_to_the_lifecycle_page(self):
        self.assertIn("](docs/lifecycle.md)", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
