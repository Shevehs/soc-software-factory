"""The GitHub Copilot harness: the review-change agent and the command guard."""

import json
import re
import subprocess
import sys
import unittest

from test_claude_harness import ROOT, HarnessCase, run_factory

from soc_factory import render

AGENT = ".github/agents/review-change.agent.md"
GUARD = ".github/hooks/guard.py"
HOOKS = ".github/hooks/factory-guard.json"


class ReviewerTests(HarnessCase):
    def test_1_copilot_gets_the_shared_reviewer(self):
        target = self.repo("copilot")
        source = ROOT / "assets/agents/review-change.md"
        self.assertEqual((target / AGENT).read_bytes(), source.read_bytes())
        for tool in ("claude-code", "codex", "genie-code"):
            self.assertNotIn(AGENT, render.render({"tool": tool, "no_ci": True}), tool)

    def test_2_the_reviewer_only_reads_and_searches(self):
        text = (self.repo("copilot") / AGENT).read_text(encoding="utf-8")
        tools = re.search(r"(?m)^tools: (.*)$", text)[1]
        self.assertLessEqual({t.strip() for t in tools.split(",")}, {"Read", "Grep", "Glob"})

    def test_3_it_can_be_declined_and_update_removes_it(self):
        self.assertFalse((self.repo("copilot", "--without", "review-change") / AGENT).exists())
        target = self.repo("copilot")
        rc, out = run_factory("update", "--target", str(target), "--without", "review-change")
        self.assertEqual(rc, 0, out)
        self.assertFalse((target / AGENT).exists(), out)
        self.assertTrue((target / GUARD).exists())


class LintTests(HarnessCase):
    def test_the_python_profile_does_not_lint_the_installed_guard(self):
        for tool, guard in (("claude-code", ".claude/hooks/guard.py"), ("copilot", GUARD)):
            for extra in ((), ("--no-ci",)):
                with self.subTest(tool=tool, extra=extra):
                    text = (self.repo(tool, "--profile", "python", *extra) / "ruff.toml").read_text()
                    self.assertIn('"%s",' % guard, text)
                    self.assertIn("force-exclude = true", text)


class GuardTests(HarnessCase):
    def setUp(self):
        self.target = self.repo("copilot")

    def run_guard(self, stdin):
        """Run the guard the way the installed hook file does."""
        hook = json.loads((self.target / HOOKS).read_text())["hooks"]["preToolUse"][0]
        return subprocess.run(
            ["sh", "-c", hook["bash"]],
            cwd=str(self.target / hook["cwd"]),
            input=stdin,
            capture_output=True,
            text=True,
        )

    def call(self, tool, args, as_text=False):
        """True when the guard refuses the tool call; both encodings of the arguments are accepted."""
        event = {"toolName": tool, "toolArgs": json.dumps(args) if as_text else args, "cwd": str(self.target)}
        proc = self.run_guard(json.dumps(event))
        if proc.returncode == 0:
            self.assertEqual(proc.stdout, "", proc.stderr)
            return False
        self.assertEqual(proc.returncode, 2, proc.stderr)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["permissionDecision"], "deny")
        self.assertIn("factory guard", answer["permissionDecisionReason"])
        return True

    def test_the_hook_runs_before_every_tool(self):
        data = json.loads((self.target / HOOKS).read_text())
        self.assertEqual(data["version"], 1)
        self.assertNotIn("matcher", data["hooks"]["preToolUse"][0])

    def test_4_it_refuses_the_forbidden_commands(self):
        for command in (
            "git push --force origin feature",
            "git push origin main",
            "git push origin HEAD:master",
            "gh pr merge 3",
            "gh pr review 3 --approve",
        ):
            for as_text in (False, True):
                with self.subTest(command=command, as_text=as_text):
                    self.assertTrue(self.call("bash", {"command": command}, as_text))

    def test_5_it_refuses_secret_files_to_the_file_tools(self):
        for path in (".env", "app/.env.production", "certs/server.pem", "id.key", "~/.ssh/id_rsa"):
            for tool in ("view", "grep"):
                with self.subTest(path=path, tool=tool):
                    self.assertTrue(self.call(tool, {"path": path}))
        self.assertTrue(self.call("view", {"filePath": str(self.target / ".env")}, as_text=True))

    def test_5_the_secret_list_is_the_one_claude_code_denies(self):
        denied = json.loads((ROOT / "harnesses/claude-code/settings.json").read_text())["permissions"]["deny"]
        sys.path.insert(0, str(ROOT / "guardrails/agents"))
        self.addCleanup(sys.path.pop, 0)
        import guard

        ours = list(guard.SECRET_NAMES) + [folder + "/**" for folder in guard.SECRET_FOLDERS]
        ours += list(guard.SECRET_HOME_FILES)
        self.assertEqual(sorted("Read(%s)" % p for p in ours), sorted(denied))

    def test_5_secret_folders_are_refused_whatever_the_case(self):
        self.assertTrue(self.call("view", {"path": "~/.AWS/credentials"}))

    def test_6_a_glob_that_leaves_secrets_out_goes_through(self):
        self.assertFalse(self.call("grep", {"pattern": "x", "path": "src", "glob": "!*.pem"}))

    def test_6_ordinary_work_goes_through(self):
        for tool, args in (
            ("bash", {"command": "git push -u origin feat/x"}),
            ("bash", {"command": "cp .env.example .env"}),
            ("view", {"path": "src/app.py"}),
            ("view", {"path": ".env.example"}),
            ("grep", {"pattern": ".env", "path": "docs"}),
            ("edit", {"path": "src/app.py"}),
        ):
            with self.subTest(tool=tool, args=args):
                self.assertFalse(self.call(tool, args))

    def test_edits_to_the_guard_and_its_hook_file_are_refused(self):
        for rel in (GUARD, HOOKS):
            for path in (rel, "./" + rel, str(self.target / rel), ".github/x/../" + rel[len(".github/") :]):
                for tool in ("edit", "create"):
                    with self.subTest(path=path, tool=tool):
                        self.assertTrue(self.call(tool, {"path": path}))
        self.assertTrue(self.call("edit", {"filePath": GUARD.upper()}, as_text=True))
        # new content far longer than a file name must not switch the check off
        self.assertTrue(self.call("create", {"file_text": "x" * 5000, "path": GUARD}))

    def test_other_edits_go_through(self):
        for path in (".github/workflows/ci.yml", ".github/hooks/mine.json", "src/guard.py"):
            with self.subTest(path=path):
                self.assertFalse(self.call("edit", {"path": path}))

    def test_text_that_only_mentions_the_guard_goes_through(self):
        args = {"path": "docs/notes.md", "file_text": "The guard is %s, run by %s." % (GUARD, HOOKS)}
        self.assertFalse(self.call("create", args))
        self.assertFalse(self.call("view", {"path": GUARD}))

    def test_7_what_it_cannot_read_goes_through(self):
        for stdin in ("", "not json", "[]", '{"toolName": "bash"}', '{"toolName": "bash", "toolArgs": "x"}'):
            with self.subTest(stdin=stdin):
                proc = self.run_guard(stdin)
                self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)

    def test_8_claude_code_still_leaves_secrets_to_its_deny_rules(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "cat .env"}, "cwd": str(self.target)}
        self.assertEqual(self.run_guard(json.dumps(event)).returncode, 0)

    def test_9_doctor_fails_without_the_guard_or_its_hook_file(self):
        for rel in (GUARD, HOOKS):
            with self.subTest(rel=rel):
                target = self.repo("copilot")
                (target / rel).unlink()
                rc, out = run_factory("doctor", "--target", str(target))
                self.assertNotEqual(rc, 0, out)
                self.assertTrue(any(line.startswith("FAIL") and rel in line for line in out.split("\n")), out)


if __name__ == "__main__":
    unittest.main()
