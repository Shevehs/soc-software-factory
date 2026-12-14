"""Copilot: partial protection against shell writes and MCP merges (approved test cases 1 to 10)."""

import json
import unittest

from test_claude_harness import ROOT
from test_copilot_harness import GUARD, HOOKS
from test_copilot_switches import SETTINGS, Calls

FILES = (GUARD, HOOKS, SETTINGS[0], SETTINGS[2])
OUTPUTS = (">", ">>", ">|", "&>", "&>>", ">&", "<>", "2>")


class ShellCase(Calls):
    def assert_shell(self, refused, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.call("bash", {"command": command}), refused)


class ShellTests(ShellCase):
    def test_1_a_redirect_onto_a_protected_file_is_refused(self):
        for rel in FILES:
            self.assert_shell(True, *("echo x %s %s" % (op, rel) for op in OUTPUTS))
        self.assert_shell(
            True,
            *("echo x > %s" % path for path in self.forms(GUARD)),
            "echo x >%s" % GUARD,
            "bash -c 'echo x > %s'" % GUARD,
            "cd .github/hooks && echo x > guard.py",
            "cat <<EOF > %s\nx\nEOF" % GUARD,
        )

    def test_2_copying_moving_or_deleting_one_is_refused(self):
        for rel in FILES:
            self.assert_shell(
                True,
                "cp other %s" % rel,
                "cp -f other %s" % rel,
                "mv other %s" % rel,
                "mv %s elsewhere" % rel,
                "ln -sf other %s" % rel,
                "install -m 755 other %s" % rel,
                "rm %s" % rel,
                "unlink %s" % rel,
                "xargs rm %s" % rel,
                "echo %s | xargs rm" % rel,
                "curl -s -o %s https://example.org/x" % rel,
                "curl --output %s https://example.org/x" % rel,
                "sudo rm -f %s" % rel,
            )
        self.assert_shell(
            True, "cd .github/hooks && rm guard.py", "bash -c 'cd .github && rm hooks/guard.py'"
        )

    def test_3_editing_in_place_or_through_git_is_refused(self):
        for rel in FILES:
            self.assert_shell(
                True,
                "sed -i 's/a/b/' %s" % rel,
                "sed -i.bak -e 's/a/b/' %s" % rel,
                "sed --in-place 's/a/b/' %s" % rel,
                "echo x | tee %s" % rel,
                "echo x | tee -a %s" % rel,
                "truncate -s 0 %s" % rel,
                "dd if=/dev/null of=%s" % rel,
                "git mv %s elsewhere" % rel,
                "git rm %s" % rel,
                "git restore %s" % rel,
                "git restore --source HEAD~1 %s" % rel,
                "git checkout -- %s" % rel,
                "git checkout HEAD~1 -- %s" % rel,
            )

    def test_2_and_3_grouped_options_and_git_folders(self):
        self.assert_shell(
            True,
            "curl -sSLo %s https://example.org/x" % SETTINGS[2],
            "curl -so %s https://example.org/x" % GUARD,
            "cp -rt .github/hooks guard.py",
            "git -C .github/hooks rm guard.py",
            "git -C .github restore hooks/guard.py",
        )

    def test_4_a_folder_that_holds_one_is_not_removed_moved_or_copied_into(self):
        self.assert_shell(
            True,
            "rm -rf .github",
            "rm -rf .github/hooks/",
            "mv .github old",
            "mv .claude old",
            "rm -rf .claude/hooks",
            "mv .claude/hooks /tmp/h",
            "cp x.json .claude/",
            "cp -r hooks .github",
            "mv guard.py .github/hooks",
            "cp -t .github/hooks guard.py",
        )
        self.assert_shell(False, "rm -rf .github/workflows", "cp ci.yml .github/workflows/", "cp other .")

    def test_5_copilot_config_does_not_switch_the_hooks_off(self):
        self.assert_shell(
            True,
            "copilot config disableAllHooks true",
            "copilot config --repo disableAllHooks true",
            "copilot config --local disableAllHooks true",
        )
        self.assert_shell(
            False,
            "copilot config --repo disableAllHooks",
            "copilot config disableAllHooks false",
            "copilot config --rm disableAllHooks",
            "copilot config model x",
        )

    def test_6_cleanup_and_index_only_git_commands_go_through(self):
        self.assert_shell(
            False,
            "cd .github && ls workflows/*.tmp | xargs rm",
            "find .github -name '*.bak' | xargs rm",
            "git diff .claude && ls *.tmp | xargs rm -f",
            "git rm --cached .claude/settings.local.json",
            "git restore --staged .claude",
            "curl -sSLo docs/a.md https://example.org/x",
        )
        self.assert_shell(True, "git restore --staged --worktree %s" % GUARD)

    def test_6_ordinary_work_goes_through(self):
        self.assert_shell(
            False,
            "cat %s" % GUARD,
            "grep -n deny %s" % GUARD,
            "diff %s other" % GUARD,
            "cp %s /tmp/copy.py" % GUARD,
            "ln -s %s link.py" % GUARD,
            "cat %s > /tmp/out" % GUARD,
            "python3 -I %s 2>&1" % GUARD,
            "echo x > docs/a.md",
            "sed -i 's|%s|x|' docs/a.md" % GUARD,
            "sed -n 1p %s" % GUARD,
            "git commit -m 'rm %s'" % GUARD,
            "cat <<'EOF' > docs/a.md\nrm %s\nEOF" % GUARD,
            "git checkout -b feat/x",
            "git checkout main",
            "rm build/out.txt",
            "echo %s" % GUARD,
        )


class McpTests(ShellCase):
    REPO = {"owner": "o", "repo": "r"}

    def test_7_a_merge_and_an_approval_are_refused(self):
        for prefix in ("", "github-", "github/", "mcp__github__"):
            with self.subTest(prefix=prefix):
                self.assertTrue(self.call(prefix + "merge_pull_request", dict(self.REPO, pullNumber=1)))
                name = prefix + "pull_request_review_write"
                for method in ("create", "submit_pending"):
                    args = dict(self.REPO, method=method, event="APPROVE")
                    self.assertTrue(self.call(name, args))
                for event in ("COMMENT", "REQUEST_CHANGES"):
                    self.assertFalse(self.call(name, dict(self.REPO, method="create", event=event)))
                self.assertFalse(self.call(name, dict(self.REPO, method="create")))

    def test_8_a_file_write_on_the_default_branch_is_refused(self):
        for tool in ("push_files", "create_or_update_file", "delete_file"):
            for branch in ("main", "master", "refs/heads/main"):
                with self.subTest(tool=tool, branch=branch):
                    self.assertTrue(self.call("github-" + tool, dict(self.REPO, branch=branch)))
            self.assertFalse(self.call("github-" + tool, dict(self.REPO, branch="feat/x")))
        self.assertFalse(self.call("filesystem-delete_file", {"path": "docs/a.md"}))
        self.assertFalse(self.call("filesystem-create_or_update_file", {"path": "a", "branch": "main"}))


class ClaudeAndDocsTests(unittest.TestCase):
    def test_9_claude_code_behaves_as_before(self):
        import subprocess
        import sys

        for command in ("rm .claude/hooks/guard.py", "echo x > .claude/settings.json", "rm -rf .github"):
            event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(ROOT)}
            done = subprocess.run(
                [sys.executable, "-I", str(ROOT / "guardrails/agents/guard.py")],
                input=json.dumps(event),
                capture_output=True,
                text=True,
            )
            self.assertEqual(done.returncode, 0, command + done.stderr)

    def test_10_the_documentation_says_it_is_partial(self):
        readme = " ".join((ROOT / "harnesses/copilot/README.md").read_text(encoding="utf-8").split())
        for needle in (
            "partial",
            "python -c",
            "variable",
            "glob",
            "gh api",
            "other MCP",
            "assumed",
            "Not tried",
        ):
            self.assertIn(needle, readme)
        baseline = (ROOT / "docs/security-baseline.md").read_text(encoding="utf-8")
        self.assertIn("partial", baseline)


if __name__ == "__main__":
    unittest.main()
