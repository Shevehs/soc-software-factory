"""The deps and sast steps: on by default, pinned, and reading their results with check_scan.py (ADR 0014)."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import copies, paths, profiles, render  # noqa: E402

BASE = {"tool": "codex", "factory_repo": "acme/factory", "sha": "a" * 40}


def workflow(**extra):
    return render.render({**BASE, **extra})[copies.WORKFLOW_PATH]


def action(name):
    return (paths.ROOT / (".github/actions/%s/action.yml" % name)).read_text()


class ScanStepTests(unittest.TestCase):
    def test_1_both_scans_run_at_the_standard_level(self):
        text = workflow()
        self.assertIn("      - uses: acme/factory/.github/actions/deps@%s\n" % ("a" * 40), text)
        sast = "      - uses: acme/factory/.github/actions/sast@%s\n        with:\n" % ("a" * 40)
        self.assertIn(
            sast + '          scope: changed\n          bandit-version: "%s"' % profiles.BANDIT_VERSION, text
        )

    def test_2_the_starter_level_runs_neither(self):
        text = workflow(level="starter")
        self.assertNotIn("/actions/deps", text)
        self.assertNotIn("/actions/sast", text)

    def test_3_a_new_repository_scans_every_file(self):
        text = workflow(profile="python", scaffold="pkg")
        self.assertIn("/actions/sast@%s\n        with:\n          scope: all\n" % ("a" * 40), text)

    def test_4_no_permission_beyond_reading_the_contents(self):
        text = workflow()
        for needle in ("security-events", "actions: read", "pull-requests"):
            self.assertNotIn(needle, text)

    def test_5_a_copied_install_copies_the_actions_and_the_check(self):
        files = render.render({**BASE, "vendor": True})
        for rel in (
            ".github/factory/actions/deps/action.yml",
            ".github/factory/actions/sast/action.yml",
            ".github/scripts/check_scan.py",
        ):
            self.assertIn(rel, files)
        self.assertNotIn(
            ".github/scripts/check_scan.py", render.render({**BASE, "vendor": True, "level": "starter"})
        )

    def test_6_the_osv_image_is_pinned_by_digest_and_reads_the_repository_only(self):
        text = action("deps")
        self.assertRegex(text, r"default: v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}\n")
        self.assertIn('-v "$PWD:/src:ro"', text)

    def test_7_deps_never_passes_silently(self):
        text = action("deps")
        self.assertIn('if [ "$rc" != 0 ] && [ "$rc" != 1 ]; then', text)  # an error of the tool fails
        self.assertIn('grep -q "Error during extraction"', text)  # a lock file it could not read fails
        self.assertIn("--root /src", text)

    def test_8_sast_ignores_nosec_and_runs_once(self):
        text = action("sast")
        self.assertIn("--ignore-nosec", text)
        self.assertNotIn("xargs", text)  # several runs would leave only the last results file
        self.assertIn('"bandit==${BANDIT_VERSION}"', text)

    def test_9_both_read_their_results_with_the_check(self):
        for name in ("deps", "sast"):
            with self.subTest(name=name):
                text = action(name)
                self.assertIn("SCRIPT: ${{ github.action_path }}/../../../scripts/check_scan.py", text)
                self.assertRegex(text, r'python3 -I "\$SCRIPT" --scanner %s ' % name)
                self.assertIn("default: .factory/scan-exceptions.json", text)

    def test_10_the_pin_is_a_version(self):
        self.assertRegex(profiles.BANDIT_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertTrue(
            re.search(
                r"BANDIT_VERSION = .*# pinned", (paths.ROOT / "src/soc_factory/profiles.py").read_text()
            )
        )


if __name__ == "__main__":
    unittest.main()
