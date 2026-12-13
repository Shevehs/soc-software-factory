"""`sync` announces what `update` would do to a retired skill or sub-agent."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import test_sync  # noqa: E402
from test_retire_assets import AGENT, retired  # noqa: E402


class RetiredAssetStatusTests(test_sync.SyncCase):
    HARNESS = "claude-code"

    def sync_without_them(self):
        first, second = retired()
        with first, second:
            return self.sync()

    def test_a_retired_asset_is_a_step_left(self):
        rc, out = self.sync_without_them()
        self.assertEqual(rc, 1, out)
        self.assertIn("files: remove   %s" % AGENT, out)
        self.assertNotIn("files: up to date", out)

    def test_an_edited_retired_asset_is_announced_as_kept(self):
        (self.repo / AGENT).write_text("ours\n")
        self.push("our version")
        rc, out = self.sync_without_them()
        self.assertEqual(rc, 1, out)
        self.assertIn("files: kept     %s" % AGENT, out)

    def test_a_deleted_retired_asset_is_not_to_be_restored(self):
        (self.repo / AGENT).unlink()
        self.push("delete it")
        rc, out = self.sync_without_them()
        self.assertEqual(rc, 1, out)
        self.assertIn("files: forget   %s" % AGENT, out)
        self.assertNotIn("restore them from git history", out)
