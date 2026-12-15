"""The same refusals on Claude Code and Copilot, as docs/agent-contract.md states (test cases 1 to 8)."""

import json
import os
import re
import subprocess
import unittest

import test_sync
from test_claude_harness import GUARD, ROOT, SETTINGS, HarnessCase, run_factory
from test_copilot_harness import GuardTests as CopilotGuard

from soc_factory import copies, integrity, lockfile
from soc_factory.harnesses import claude_code

CONTRACT = ROOT / "docs/agent-contract.md"
LOCAL = ".claude/settings.local.json"
REPO = {"owner": "o", "repo": "r"}

# (control, what is tried): a shell command, an edit of a file, or a GitHub MCP call.
# `{guard}`, `{settings}` and `{hooks}` are the harness's own files.
REFUSED = (
    ("G1", ("shell", "git push --force origin feature")),
    ("G1", ("shell", "git push origin main")),
    ("G2", ("shell", "gh pr merge 1")),
    ("G2", ("shell", "gh pr review 1 --approve")),
    ("G3", ("edit", "{guard}")),
    ("G3", ("edit", "{settings}")),
    ("G4", ("shell", "rm {guard}")),
    ("G4", ("shell", "echo x > {settings}")),
    ("G4", ("shell", "rm -rf {hooks}")),
    ("G5", ("mcp", "merge_pull_request", dict(REPO, pullNumber=1))),
    ("G5", ("mcp", "pull_request_review_write", dict(REPO, method="create", event="APPROVE"))),
    ("G5", ("mcp", "create_or_update_file", dict(REPO, branch="main"))),
)
ORDINARY = (
    ("shell", "cat {guard}"),
    ("shell", "git commit -m 'note on {settings}'"),
    ("shell", "git push origin feature"),
    ("edit", ".github/workflows/guardrails.yml"),
    ("edit", "CLAUDE.md"),
    ("edit", "docs/a.md"),
    ("mcp", "pull_request_review_write", dict(REPO, method="create", event="COMMENT")),
    ("mcp", "create_or_update_file", dict(REPO, branch="feat/x")),
)


class Claude(HarnessCase):
    def setUp(self):
        self.target = self.repo()
        self.entries = self.settings(self.target)["hooks"]["PreToolUse"]

    def run_hook(self, tool, tool_input, env=None):
        """Run the hooks registered for `tool` as Claude Code does; (ran, refused)."""
        event = {"tool_name": tool, "tool_input": tool_input, "cwd": str(self.target)}
        environ = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.target), **(env or {}))
        ran = refused = False
        for entry in self.entries:
            if not claude_code.matcher_covers(entry["matcher"], tool):
                continue
            proc = subprocess.run(
                ["sh", "-c", entry["hooks"][0]["command"]],
                input=json.dumps(event),
                capture_output=True,
                text=True,
                env=environ,
            )
            self.assertIn(proc.returncode, (0, 2), proc.stderr)
            self.assertNotIn("not checked", proc.stderr)
            ran, refused = True, refused or proc.returncode == 2
        return ran, refused

    def refused(self, tool, tool_input, **env):
        return self.run_hook(tool, tool_input, env)[1]

    def attempt(self, row):
        files = {"guard": GUARD, "settings": SETTINGS, "hooks": ".claude/hooks"}
        if row[0] == "shell":
            return self.refused("Bash", {"command": row[1].format(**files)})
        if row[0] == "edit":
            path = str(self.target / row[1].format(**files))
            return self.refused("Edit", {"file_path": path, "old_string": "a", "new_string": "b"})
        return self.refused("mcp__github__" + row[1], row[2])


class ClaudeTests(Claude):
    def test_1_shell_commands_on_the_guard_and_settings_are_refused(self):
        for tool in ("Bash", "PowerShell"):  # Claude Code runs a `Bash` matcher for `Monitor` too
            for command in (
                "rm %s" % GUARD,
                "mv %s /tmp/g" % GUARD,
                "echo x > %s" % SETTINGS,
                "cp x %s" % LOCAL,
                "sed -i 's/a/b/' %s" % SETTINGS,
                "rm -rf .claude/hooks",
                "mv .claude old",
            ):
                with self.subTest(tool=tool, command=command):
                    self.assertTrue(self.refused(tool, {"command": command}))

    def test_2_the_edit_tools_are_refused_on_those_files_only(self):
        home = os.path.expanduser("~/.claude/settings.json")
        for path in (GUARD, SETTINGS, LOCAL, home):
            full = path if os.path.isabs(path) else str(self.target / path)
            with self.subTest(path=path):
                self.assertTrue(self.refused("Edit", {"file_path": full}))
                self.assertTrue(self.refused("Write", {"file_path": full, "content": "x"}))
                self.assertTrue(self.refused("NotebookEdit", {"notebook_path": full, "new_source": "x"}))
        moved = str(self.target / "config")
        self.assertTrue(
            self.refused("Edit", {"file_path": moved + "/settings.json"}, CLAUDE_CONFIG_DIR=moved)
        )
        for path in (".claude/agents/a.md", ".claude/skills/a/SKILL.md", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertFalse(self.refused("Edit", {"file_path": str(self.target / path)}))
        self.assertFalse(self.refused("Write", {"file_path": "docs/a.md", "content": SETTINGS}))
        self.assertFalse(self.refused("NotebookEdit", {"notebook_path": "a.ipynb", "new_source": SETTINGS}))
        self.assertFalse(self.refused("TodoWrite", {"todos": []}))

    def test_3_github_mcp_merges_approvals_and_writes_to_main_are_refused(self):
        for row in (r for r in REFUSED if r[1][0] == "mcp"):
            with self.subTest(row=row):
                self.assertTrue(self.attempt(row[1]))
        self.assertFalse(self.refused("mcp__filesystem__delete_file", {"path": "docs/a.md"}))

    def test_4_the_hook_runs_before_every_tool_it_reads(self):
        for tool in ("Bash", *claude_code.GUARDED_TOOLS):
            with self.subTest(tool=tool):
                self.assertTrue(any(claude_code.matcher_covers(e["matcher"], tool) for e in self.entries))
        self.assertEqual(claude_code.guard_unseen(self.target), [])

    def test_8_ordinary_work_goes_through(self):
        for row in ORDINARY:
            with self.subTest(row=row):
                self.assertFalse(self.attempt(row))


def old_settings(target):
    """The installed settings as they were before this change: the guard before Bash only."""
    path = target / SETTINGS
    data = json.loads(path.read_text())
    entry = data["hooks"]["PreToolUse"][0]
    entry["matcher"] = "Bash"
    data["hooks"]["PreToolUse"] = [entry]
    path.write_text(json.dumps(data, indent=2) + "\n")
    lock = json.loads((target / lockfile.LOCK_PATH).read_text())
    lock["files"][SETTINGS] = integrity.file_digest(path)
    (target / lockfile.LOCK_PATH).write_text(json.dumps(lock))
    return data


class UpgradeTests(HarnessCase):
    def doctor(self, target):
        return run_factory("doctor", "--target", str(target))

    def test_5_an_unchanged_installation_is_brought_up_to_date(self):
        target = self.repo()
        old_settings(target)
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertEqual(claude_code.guard_unseen(target), [], out)

    def test_5_a_changed_file_is_merged_by_hand_then_warned_about(self):
        target = self.repo()
        data = old_settings(target)
        data["env"] = {"OWN": "1"}
        (target / SETTINGS).write_text(json.dumps(data))
        rc, out = run_factory("update", "--target", str(target))
        self.assertTrue((target / (SETTINGS + ".factory-new")).is_file(), out)
        rc, out = self.doctor(target)
        self.assertEqual(rc, 1, out)
        self.assertIn("factory-new", out)
        (target / (SETTINGS + ".factory-new")).unlink()
        rc, out = run_factory("update", "--target", str(target), "--keep", SETTINGS)
        self.assertEqual(rc, 0, out)
        rc, out = self.doctor(target)
        self.assertRegex(out, r"WARN +\.claude/settings\.json: the guard does not run before .*MCP tools")
        self.assertNotIn("FAIL  .claude/settings.json", out)


class SyncTests(test_sync.SyncCase):
    HARNESS = "claude-code"

    def test_5_sync_warns_the_same(self):
        self.expect(0, "nothing to do")
        path = self.repo / SETTINGS
        data = json.loads(path.read_text())
        data["hooks"]["PreToolUse"] = data["hooks"]["PreToolUse"][:1]
        path.write_text(json.dumps(data))
        self.push("guard before Bash only")
        out = self.sync()[1]
        self.assertIn("the guard does not run before MCP tools", out)


class ContractTests(Claude):
    def table(self):
        """control id -> cells, for every row of the contract's tables."""
        rows = {}
        for line in CONTRACT.read_text(encoding="utf-8").split("\n"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if line.startswith("|") and re.fullmatch(r"[GR]\d", cells[0]):
                rows[cells[0]] = cells[1:]
        return rows

    def copilot(self, row):
        self.target = self.other
        files = {
            "guard": ".github/hooks/guard.py",
            "settings": ".github/copilot/settings.json",
            "hooks": ".github/hooks",
        }
        if row[0] == "shell":
            return CopilotGuard.call(self, "bash", {"command": row[1].format(**files)})
        if row[0] == "edit":
            return CopilotGuard.call(self, "edit", {"path": row[1].format(**files)})
        return CopilotGuard.call(self, "github-" + row[1], row[2])

    run_guard = CopilotGuard.run_guard

    def test_6_each_refusal_holds_on_both_harnesses(self):
        claude, self.other = self.target, self.repo("copilot")
        for control, row in REFUSED:
            with self.subTest(control=control, row=row):
                self.target = claude
                self.assertTrue(self.attempt(row))
                self.assertTrue(self.copilot(row))
        for row in ORDINARY:
            with self.subTest(row=row):
                self.target = claude
                self.assertFalse(self.attempt(row))
                self.assertFalse(self.copilot(row))

    def test_6_secret_files_are_refused_by_what_the_contract_names(self):
        denied = self.settings(self.target)["permissions"]["deny"]
        self.assertIn("Read(.env)", denied)
        self.target = self.repo("copilot")
        self.assertTrue(CopilotGuard.call(self, "view", {"path": ".env"}))

    def test_7_every_control_it_claims_is_checked(self):
        rows = self.table()
        claude, copilot = self.repo(), self.repo("copilot")
        both = (claude, copilot)
        installed = {
            "R1": all((t / "AGENTS.md").is_file() for t in both),
            "R2": (claude / ".claude/agents/review-change.md").is_file()
            and (copilot / ".github/agents/review-change.agent.md").is_file(),
            "R3": self.settings(claude)["sandbox"]["enabled"],
            "R4": all("trailers" in (t / copies.WORKFLOW_PATH).read_text() for t in both),
        }
        checked = {control for control, _ in REFUSED} | {"G6"} | set(installed)
        self.assertEqual(sorted(rows), sorted(checked))
        self.assertTrue(all(installed.values()), installed)
        for control, cells in rows.items():
            with self.subTest(control=control):
                for cell in cells[1:]:
                    self.assertRegex(cell, r"^(met|partial|no)\b")
        for control in ("G1", "G2", "G3", "G4", "G5", "G6"):
            self.assertEqual([c.split()[0] for c in rows[control][3:]], ["no", "no"], control)

    def test_7_it_leaves_the_maintainers_decisions_open(self):
        text = " ".join(CONTRACT.read_text(encoding="utf-8").split())
        self.assertIn("Allowed tools: not decided", text)
        self.assertIn("Kiro: not decided", text)


if __name__ == "__main__":
    unittest.main()
