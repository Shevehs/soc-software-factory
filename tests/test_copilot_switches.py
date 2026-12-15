"""Copilot: patch and editor tools, and the settings files that switch hooks off (test cases 1 to 10)."""

import json
import os
import re
import unittest
from unittest import mock

import test_sync
from test_claude_harness import ROOT, HarnessCase, run_factory
from test_copilot_harness import GUARD, HOOKS, GuardTests

from soc_factory import integrity, lockfile

SETTINGS = (
    ".github/copilot/settings.json",
    ".github/copilot/settings.local.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
)
PROTECTED = (GUARD, HOOKS)


def patch(*sections, newline="\n", indent=""):
    lines = ["*** Begin Patch"]
    for header, *body in sections:
        lines += [indent + "*** " + header, *body]
    return newline.join(lines + ["*** End Patch", ""])


class Calls(HarnessCase):
    setUp = GuardTests.setUp
    run_guard = GuardTests.run_guard
    call = GuardTests.call

    def forms(self, rel):
        """The same file, written the ways an agent could write it."""
        return (
            rel,
            "./" + rel,
            str(self.target / rel),
            "docs/../" + rel,
            rel.upper(),
        )


class PatchTests(Calls):
    def test_1_a_patch_that_touches_the_guard_or_hook_file_is_refused(self):
        for rel in PROTECTED:
            for path in self.forms(rel):
                for header in ("Add File: ", "Update File: ", "Delete File: "):
                    with self.subTest(path=path, header=header):
                        self.assertTrue(self.call("apply_patch", {"input": patch([header + path, "+x"])}))
            moved_from = patch(["Update File: " + rel, "*** Move to: docs/old.py"])
            moved_onto = patch(["Update File: docs/a.py", "*** Move to: " + rel])
            second = patch(["Update File: docs/a.py", "+x"], ["Update File: " + rel, "+y"])
            crlf = patch(["Update File: " + rel, "+x"], newline="\r\n")
            indented = patch(["Update File: " + rel, "+x"], indent="  ")
            for text in (moved_from, moved_onto, second, crlf, indented):
                with self.subTest(patch=text):
                    self.assertTrue(self.call("apply_patch", {"input": text}))

    def test_1_a_symlinked_path_is_refused(self):
        os.symlink(self.target / GUARD, self.target / "link.py")
        self.assertTrue(self.call("apply_patch", {"input": patch(["Update File: link.py", "+x"])}))
        self.assertTrue(self.call("edit", {"path": "link.py"}))

    def test_2_a_patch_on_other_files_goes_through(self):
        for body in ("+x", "+see %s" % GUARD, "+*** Update File: %s" % GUARD, "-.claude/settings.json"):
            with self.subTest(body=body):
                self.assertFalse(self.call("apply_patch", {"input": patch(["Update File: docs/a.md", body])}))
        for key in ("file_text", "new_str", "old_str", "content", "insert_text", "new_string", "old_string"):
            with self.subTest(key=key):
                self.assertFalse(
                    self.call("edit", {"path": ".gitignore", key: ".claude/settings.local.json"})
                )

    def test_1_a_patch_is_read_under_any_key(self):
        for key in ("content", "file_text", "new_str"):
            with self.subTest(key=key):
                self.assertTrue(self.call("apply_patch", {key: patch(["Update File: " + GUARD, "+x"])}))

    def test_5_the_user_settings_moved_by_copilot_home_are_refused(self):
        with mock.patch.dict(os.environ, {"COPILOT_HOME": str(self.target / "home")}):
            self.assertTrue(self.call("edit", {"path": str(self.target / "home/settings.json")}))

    def test_3_a_patch_sent_as_plain_text_is_judged_the_same_way(self):
        def raw(text):
            event = {"toolName": "apply_patch", "toolArgs": text, "cwd": str(self.target)}
            return self.run_guard(json.dumps(event)).returncode

        self.assertEqual(raw(patch(["Update File: " + GUARD, "+x"])), 2)
        self.assertEqual(raw(patch(["Update File: docs/a.md", "+x"])), 0)

    def test_4_the_other_editor_views_the_guard_but_does_not_change_it(self):
        for command in ("str_replace", "create", "insert", "undo_edit"):
            with self.subTest(command=command):
                self.assertTrue(self.call("str_replace_editor", {"command": command, "path": GUARD}))
        self.assertTrue(self.call("str_replace_editor", {"path": GUARD}))
        self.assertFalse(self.call("str_replace_editor", {"command": "view", "path": GUARD}))
        self.assertTrue(self.call("str_replace_editor", {"command": "view", "path": ".env"}))


class SettingsFileTests(Calls):
    def test_5_the_settings_files_are_viewed_not_changed(self):
        home = "~/.copilot/settings.json"
        for rel in SETTINGS + (home,):
            paths = (rel,) if rel == home else self.forms(rel)
            for path in paths:
                with self.subTest(path=path):
                    for tool in ("edit", "create", "str_replace_editor"):
                        self.assertTrue(self.call(tool, {"path": path}), tool)
                    for header in ("Add File: ", "Update File: ", "Delete File: "):
                        text = patch([header + path, "+x"])
                        self.assertTrue(self.call("apply_patch", {"input": text}), header)
                    moved = patch(["Update File: " + path, "*** Move to: docs/x.json"])
                    self.assertTrue(self.call("apply_patch", {"input": moved}))
                    self.assertFalse(self.call("view", {"path": path}))
        self.assertFalse(self.call("edit", {"path": ".claude/agents/x.md"}))
        self.assertFalse(self.call("edit", {"path": "app/settings.json"}))

    def test_6_rg_does_not_search_secret_files(self):
        self.assertTrue(self.call("rg", {"pattern": "x", "path": ".env"}))
        self.assertFalse(self.call("rg", {"pattern": "x", "path": "src"}))

    def test_7_what_it_cannot_read_goes_through(self):
        for args in ({}, {"input": "not a patch at all, only words"}, {"input": 7}):
            with self.subTest(args=args):
                self.assertFalse(self.call("apply_patch", args))


class DoctorTests(HarnessCase):
    def doctor(self, target):
        return run_factory("doctor", "--target", str(target))

    def write(self, target, rel, text):
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        (target / rel).write_text(text, encoding="utf-8")

    def failed(self, out, rel):
        return any(line.startswith("FAIL") and rel in line for line in out.split("\n"))

    def test_8_doctor_fails_when_a_settings_file_switches_the_hooks_off_or_cannot_be_read(self):
        for rel in SETTINGS:
            for text in ('{"disableAllHooks": true}', "{not json", "[]"):
                with self.subTest(rel=rel, text=text):
                    target = self.repo("copilot")
                    self.write(target, rel, text)
                    rc, out = self.doctor(target)
                    self.assertEqual(rc, 1, out)
                    self.assertTrue(self.failed(out, rel), out)
            for text in ('{"disableAllHooks": false}', "{}"):
                with self.subTest(rel=rel, text=text):
                    target = self.repo("copilot")
                    self.write(target, rel, text)
                    rc, out = self.doctor(target)
                    self.assertEqual(rc, 0, out)

    def test_9_a_claude_code_installation_behaves_as_before(self):
        target = self.repo("claude-code")
        self.write(target, ".github/copilot/settings.json", '{"disableAllHooks": true}')
        rc, out = self.doctor(target)
        self.assertEqual(rc, 0, out)

    def test_10_update_brings_the_guard_and_the_code_owner(self):
        target = self.repo("copilot", "--codeowner", "@you")
        owners = (target / ".github/CODEOWNERS").read_text()
        self.assertRegex(owners, r"(?m)^/\.claude/ +@you$")
        self.assertRegex(owners, r"(?m)^\*\*/\.claude/ +@you$")
        # as an installation made before this change
        lock_path = target / lockfile.LOCK_PATH
        lock = json.loads(lock_path.read_text())
        for rel, text in (
            (GUARD, "# old\n"),
            (".github/CODEOWNERS", re.sub(r"(?m)^.*\.claude.*\n", "", owners)),
        ):
            (target / rel).write_text(text)
            lock["files"][rel] = integrity.file_digest(target / rel)
        lock_path.write_text(json.dumps(lock))
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertIn("apply_patch", (target / GUARD).read_text())
        self.assertIn("/.claude/", (target / ".github/CODEOWNERS").read_text())


class SyncTests(test_sync.SyncCase):
    HARNESS = "copilot"

    def test_8_sync_reports_the_same(self):
        self.expect(0, "nothing to do")
        path = self.repo / ".claude/settings.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text('{"disableAllHooks": true}')
        self.push("hooks off")
        self.expect(1, ".claude/settings.json", "disableAllHooks")


class ReadmeTests(unittest.TestCase):
    def test_11_the_readme_names_each_gap_and_says_nothing_was_tried(self):
        text = " ".join((ROOT / "harnesses/copilot/README.md").read_text(encoding="utf-8").split())
        for needle in (
            "Not tried with GitHub Copilot",
            "disableAllHooks",
            "copilot config --repo",
            "trusted folder",
            "allowManagedHooksOnly",
            "strictPluginOnlyCustomization",
            "sandbox",
            "GitHub Actions",
            "apply_patch",
        ):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
