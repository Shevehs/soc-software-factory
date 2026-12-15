"""One soc-factory skill (ADR 0002, step 2), and `init` asking for the options left out."""

import contextlib
import io
import json
import re
import unittest
from unittest import mock

from test_claude_harness import ROOT, HarnessCase, run_factory

from soc_factory import cli, options, render

FOLDERS = {"claude-code": ".claude/skills", "codex": ".agents/skills", "copilot": ".github/skills"}


class SkillTests(HarnessCase):
    def test_1_each_agent_gets_one_skill(self):
        for tool, folder in FOLDERS.items():
            target = self.repo(tool)
            self.assertTrue((target / folder / "soc-factory/SKILL.md").is_file(), tool)
            for old in ("factory", "factory-setup"):
                self.assertFalse((target / folder / old).exists(), tool)
        files = render.render({"tool": "genie-code", "no_ci": True})
        self.assertNotIn("SKILL.md", " ".join(files))

    def test_2_the_skill_keeps_the_rules(self):
        text = (ROOT / "assets/skills/soc-factory/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: soc-factory\n", text)
        flat = " ".join(text.split())
        for rule in (
            "Never approve or merge a pull request",
            "Never push, open a pull request or apply the GitHub ruleset without an explicit yes",
            "Never edit a check",
        ):
            self.assertIn(rule, flat)
        for command in ("soc-factory doctor", "soc-factory update", "soc-factory github-setup"):
            self.assertIn(command, text)

    def old_install(self):
        """A repository as an earlier factory left it: the `factory` skill instead of `soc-factory`."""
        target = self.repo()
        lock_path = target / ".factory/lock.json"
        lock = json.loads(lock_path.read_text())
        old, new = ".claude/skills/factory/SKILL.md", ".claude/skills/soc-factory/SKILL.md"
        (target / old).parent.mkdir(parents=True)
        (target / new).rename(target / old)
        lock["files"][old] = lock["files"].pop(new)
        lock_path.write_text(json.dumps(lock))
        return target, target / old, target / new

    def test_3_update_replaces_an_unedited_old_skill(self):
        target, old, new = self.old_install()
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertFalse(old.exists(), out)
        self.assertTrue(new.is_file(), out)

    def test_3_update_keeps_and_reports_an_edited_old_skill(self):
        target, old, new = self.old_install()
        old.write_text("ours\n")
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertEqual(old.read_text(), "ours\n")
        self.assertRegex(out, r"(?m)^kept +\.claude/skills/factory/SKILL\.md")
        self.assertTrue(new.is_file())

    def test_4_an_opt_out_of_the_old_name_still_holds(self):
        self.assertFalse(
            (self.repo("claude-code", "--without", "factory") / ".claude/skills/soc-factory").exists()
        )
        target = self.repo("claude-code", "--without", "soc-factory")
        lock_path = target / ".factory/lock.json"
        lock = json.loads(lock_path.read_text())
        lock["params"]["without"] = ["factory"]
        lock_path.write_text(json.dumps(lock))
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertFalse((target / ".claude/skills/soc-factory").exists(), out)
        self.assertEqual(json.loads(lock_path.read_text())["params"]["without"], ["soc-factory"])

    def test_5_the_setup_command_is_gone(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["setup", "--harness", "codex"])


class QuestionTests(HarnessCase):
    def init(self, answers, *extra, terminal=True):
        """Run `init` in an empty repository, answering its questions; returns (target, rc, out, asked)."""
        target = self.repo_without_install()
        asked, left = [], list(answers)

        def answer(question=""):
            asked.append(question)
            self.assertTrue(left, "one question too many: %s" % question)
            return left.pop(0)

        with (
            mock.patch.object(options, "interactive", return_value=terminal),
            mock.patch("builtins.input", answer),
        ):
            rc, out = run_factory("init", "--target", str(target), "--no-ci", *extra)
        return target, rc, out, asked

    def repo_without_install(self):
        target = self.repo("claude-code", "--dry-run", "--no-ci")
        self.assertFalse((target / ".factory").exists())
        return target

    def params(self, target):
        return json.loads((target / ".factory/lock.json").read_text())["params"]

    def test_6_it_asks_for_what_was_left_out(self):
        target, rc, out, asked = self.init(["copilot", "@alice", "", "y"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(asked), 4, asked)
        params = self.params(target)
        self.assertEqual(
            (params["tool"], params["codeowner"], params["level"]), ("copilot", "@alice", "standard")
        )

    def test_6_it_does_not_ask_for_what_was_given(self):
        given = ("--harness", "codex", "--codeowner", "@a", "--level", "standard", "--profile", "python")
        _, rc, out, asked = self.init([], *given)
        self.assertEqual((rc, asked), (0, []), out)
        _, rc, out, asked = self.init(["", "", "y"], "--harness", "codex")  # no owner, recommended settings
        self.assertEqual(rc, 0, out)
        self.assertFalse(any(re.search("(?i)coding agent", question) for question in asked), asked)

    def test_6_other_settings_can_be_chosen(self):
        target, rc, out, _ = self.init(["claude-code", "@alice", "n", "standard", "python", "y"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.params(target)["profile"], "python")

    def test_the_closing_hint_names_only_an_installed_skill(self):
        _, _, out, _ = self.init([], "--harness", "codex", terminal=False)
        self.assertIn("$soc-factory setup", out)
        _, _, out, _ = self.init([], "--harness", "codex", "--without", "soc-factory", terminal=False)
        self.assertNotIn("soc-factory setup", out)

    def test_6_a_wrong_answer_is_asked_again(self):
        target, rc, out, asked = self.init(["vim", "codex", "alice", "@alice", "", "y"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(asked), 6, asked)

    def test_7_nothing_is_written_before_a_yes(self):
        for last in ("", "n", "later"):
            with self.subTest(answer=last):
                target, rc, out, _ = self.init(["claude-code", "@alice", "", last])
                self.assertNotEqual(rc, 0, out)
                self.assertIn("create   AGENTS.md", out)
                self.assertEqual(sorted(p.name for p in target.iterdir()), [".git"], out)

    def test_8_without_a_terminal_it_never_waits(self):
        target, rc, out, asked = self.init([], "--harness", "codex", terminal=False)
        self.assertEqual((rc, asked), (0, []), out)
        self.assertIsNone(self.params(target)["codeowner"])
        _, rc, out, asked = self.init([], terminal=False)
        self.assertEqual((rc, asked), (2, []), out)
        self.assertIn("--harness", out)


if __name__ == "__main__":
    unittest.main()
