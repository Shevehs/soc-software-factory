"""Fixes from the project assessment: credentials, look-alike hosts, a partly merged Claude Code file."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_claude_harness import SETTINGS, HarnessCase, run_factory  # noqa: E402

from soc_factory import cli, errors, installer, integrity, lockfile, paths  # noqa: E402
from soc_factory.integrations import git  # noqa: E402


class CredentialTests(unittest.TestCase):
    URLS = (
        "https://user:FAKE-TOKEN-123@invalid.invalid/o/r.git",
        "https://FAKE-TOKEN-123@invalid.invalid/o/r",
        "https://user:x'\"FAKE-TOKEN-123@invalid.invalid/o/r",
        "https://user:a FAKE-TOKEN-123/b@c@invalid.invalid/o/r",
        "https://invalid.invalid/o/r?token=FAKE-TOKEN-123",
        "git+https://user:FAKE-TOKEN-123@invalid.invalid/o/r",
        "user:FAKE-TOKEN-123@invalid.invalid:o/r",
    )

    def test_1_a_failing_git_command_shows_no_credential(self):
        for url in self.URLS:
            with self.assertRaises(errors.FactoryError) as caught:
                git.git(".", "ls-remote", "--", url, "HEAD")
            self.assertNotIn("FAKE-TOKEN", str(caught.exception), url)

    def test_1_upgrade_shows_no_credential(self):
        for url in self.URLS:
            lines = []
            failed = mock.Mock(returncode=1, stdout="FAKE-TOKEN-123", stderr="FAKE-TOKEN-123")
            args = cli.build_parser().parse_args(["upgrade", "--to", "a" * 40])
            with (
                mock.patch.object(paths, "PACKAGED", True),
                mock.patch.object(git, "install_record", return_value=(url, "d" * 40)),
                mock.patch.object(git.subprocess, "run", return_value=failed) as ran,
                self.assertRaises(errors.FactoryError) as caught,
            ):
                installer.cmd_upgrade(args, lines.append)
            self.assertNotIn("FAKE-TOKEN", "\n".join(lines) + str(caught.exception), url)
            self.assertTrue(ran.call_args.kwargs.get("capture_output"), url)  # nor through uv's own output

    def test_1_an_ordinary_address_keeps_git_s_message(self):
        with self.assertRaises(errors.FactoryError) as caught:
            git.git(".", "ls-remote", "--", "https://invalid.invalid/o/r", "HEAD")
        self.assertIn("invalid.invalid", str(caught.exception))

    def test_1_a_token_kept_in_origin_is_not_echoed(self):
        for url in (
            "https://invalid.invalid/o/r?token=FAKE-TOKEN-123",
            "https://u:a/FAKE-TOKEN-123@invalid.invalid/o/r",
        ):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            subprocess.run(["git", "init", "-q", tmp.name], check=True)
            subprocess.run(["git", "-C", tmp.name, "remote", "add", "origin", url], check=True)
            with self.assertRaises(errors.FactoryError) as caught:
                git.git(tmp.name, "ls-remote", "origin")
            self.assertNotIn("FAKE-TOKEN", str(caught.exception), url)

    def test_1_an_ssh_user_name_is_not_a_credential(self):
        for url in ("ssh://git@github.com/o/n", "git+ssh://git@github.com/o/n", "git@github.com:o/n"):
            self.assertFalse(git.holds_secret(url), url)
        self.assertTrue(git.holds_secret("ssh://git:FAKE@github.com/o/n"))


class HostTests(unittest.TestCase):
    def test_3_look_alike_hosts_are_not_github(self):
        for url in (
            "https://notgithub.com/o/n.git",
            "git@evilgithub.com:o/n.git",
            "https://github.com.example.org/o/n",
            "https://example.org/github.com/o/n",
        ):
            self.assertIsNone(git.REMOTE_RE.search(url), url)
        for url in (
            "https://github.com/o/n.git",
            "https://user@github.com/o/n",
            "git@github.com:o/n.git",
            "ssh://git@github.com/o/n.git",
            "git+https://github.com/o/n",
            "github.com/o/n",
        ):
            self.assertEqual(git.REMOTE_RE.search(url).groups(), ("o", "n"), url)


class SettingsGapTests(HarnessCase):
    def test_4_doctor_fails_without_the_sandbox_or_the_secret_denials(self):
        def doctor(change):
            target = self.repo()
            data = self.settings(target)
            change(data)
            (target / SETTINGS).write_text(json.dumps(data))
            return run_factory("doctor", "--target", str(target))

        for change in (
            lambda d: d.pop("sandbox"),
            lambda d: d["sandbox"].update(enabled=False),
            lambda d: d.pop("permissions"),
            lambda d: d["permissions"]["deny"].remove("Read(.env)"),
        ):
            rc, out = doctor(change)
            self.assertEqual(rc, 1, out)
            self.assertIn('merge the factory\'s "permissions" and "sandbox"', out)
        rc, out = doctor(lambda d: d["permissions"]["deny"].append("Read(secrets/**)"))
        self.assertEqual(rc, 0, out)

    def test_4_an_untouched_older_file_is_left_to_update(self):
        target = self.repo()
        data = self.settings(target)
        data["permissions"]["deny"].remove("Read(.env)")  # as an older factory would have shipped it
        (target / SETTINGS).write_text(json.dumps(data))
        lock = json.loads((target / lockfile.LOCK_PATH).read_text())
        lock["files"][SETTINGS] = integrity.file_digest(target / SETTINGS)
        (target / lockfile.LOCK_PATH).write_text(json.dumps(lock))
        rc, out = run_factory("doctor", "--target", str(target))
        self.assertEqual(rc, 1, out)
        self.assertIn("update --target", out)
        self.assertNotIn('merge the factory\'s "permissions"', out)

    def test_4_a_deleted_settings_file_is_reported_without_a_crash(self):
        target = self.repo()
        (target / SETTINGS).unlink()
        rc, out = run_factory("doctor", "--target", str(target))
        self.assertEqual(rc, 1, out)
        self.assertIn("installed files are missing", out)


if __name__ == "__main__":
    unittest.main()
