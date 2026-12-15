"""The Claude Code harness: repository settings, a command guard and an organisation template."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import cli, lockfile  # noqa: E402

SETTINGS = ".claude/settings.json"
GUARD = ".claude/hooks/guard.py"
MANAGED = ROOT / "harnesses/claude-code/managed-settings.json"


def run_factory(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            rc = cli.main(list(args))
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue()


class HarnessCase(unittest.TestCase):
    def repo(self, tool="claude-code", *extra, before=None, code=0):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", "-b", "work", str(target)], check=True)
        if before:
            before(target)
        args = ("install", "--harness", tool, "--target", str(target), "--codeowner", "@a")
        if "--no-ci" not in extra:
            args += ("--vendor",)
        rc, out = run_factory(*args, *extra)
        self.assertEqual(rc, code, out)
        return target

    def settings(self, target):
        return json.loads((target / SETTINGS).read_text())


class SettingsTests(HarnessCase):
    def check_protections(self, data):
        sandbox, permissions = data["sandbox"], data["permissions"]
        self.assertTrue(sandbox["enabled"])
        self.assertNotIn("failIfUnavailable", sandbox)
        self.assertNotIn("allowUnsandboxedCommands", sandbox)
        self.assertEqual(permissions["disableBypassPermissionsMode"], "disable")
        self.assertNotIn("disableAutoMode", data)
        for rule in ("Read(.env)", "Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(*.key)"):
            self.assertIn(rule, permissions["deny"])
        self.assertEqual(
            sandbox["excludedCommands"],
            ["gh *", "docker *", "git push *", "git fetch *", "git pull *"],
        )

    def test_1_the_installed_settings(self):
        self.check_protections(self.settings(self.repo()))

    def test_2_other_agents_get_neither(self):
        for tool in ("codex", "copilot", "genie-code"):
            target = self.repo(tool)
            self.assertFalse((target / SETTINGS).exists(), tool)
            self.assertFalse((target / GUARD).exists(), tool)

    def test_3_the_network_list(self):
        def domains(target):
            return self.settings(target)["sandbox"]["network"]["allowedDomains"]

        self.assertEqual(domains(self.repo()), ["github.com", "api.github.com"])
        python = self.repo("claude-code", "--profile", "python")
        self.assertEqual(
            domains(python), ["github.com", "api.github.com", "pypi.org", "files.pythonhosted.org"]
        )

    def test_6_editing_the_guardrail_folders_asks_first(self):
        ask = self.settings(self.repo())["permissions"]["ask"]
        for rule in ("Edit(.github/**)", "Edit(.factory/**)", "Edit(.claude/**)"):
            self.assertIn(rule, ask)

    def test_7_own_settings_are_kept_and_reported(self):
        def own(target):
            (target / ".claude").mkdir()
            (target / SETTINGS).write_text('{"model": "x"}\n')

        target = self.repo(before=own, code=2)
        self.assertEqual((target / SETTINGS).read_text(), '{"model": "x"}\n')
        self.assertTrue((target / (SETTINGS + ".factory-new")).is_file())

        target = self.repo()
        data = self.settings(target)
        data["sandbox"]["network"]["allowedDomains"].append("example.com")
        (target / SETTINGS).write_text(json.dumps(data))
        rc, out = run_factory("update", "--target", str(target))
        self.assertIn("example.com", (target / SETTINGS).read_text(), out)
        rc, out = run_factory("verify", "--target", str(target))
        self.assertIn(SETTINGS, out)
        self.assertEqual(rc, 1, out)
        rc, out = run_factory("doctor", "--target", str(target))
        self.assertIn("locally modified: %s" % SETTINGS, out)
        self.assertEqual(rc, 0, out)

    def test_8_a_changed_or_removed_guard_fails_doctor(self):
        def doctor(change):
            target = self.repo()
            change(target)
            rc, out = run_factory("doctor", "--target", str(target))
            self.assertEqual(rc, 1, out)
            self.assertIn("guard", out)

        doctor(lambda t: (t / GUARD).write_text("raise SystemExit(0)\n"))
        doctor(lambda t: (t / GUARD).unlink())

        def unregister(target):
            data = self.settings(target)
            del data["hooks"]
            (target / SETTINGS).write_text(json.dumps(data))

        doctor(unregister)

    def test_9_security_owners_own_the_folder(self):
        text = (self.repo() / ".github/CODEOWNERS").read_text()
        self.assertIn("/.claude/", [line.split()[0] for line in text.splitlines() if line.startswith("/")])

    def test_10_the_organisation_template_has_the_same_protections(self):
        data = json.loads(MANAGED.read_text())
        self.check_protections(data)
        installed = self.settings(self.repo())
        self.assertEqual(data["permissions"], installed["permissions"])


class ExistingInstallTests(HarnessCase):
    def doctor(self, target):
        return run_factory("doctor", "--target", str(target))

    def test_fix_6_own_settings_are_told_to_add_the_entry(self):
        def own(target):
            (target / ".claude").mkdir()
            (target / SETTINGS).write_text("{}\n")

        rc, out = self.doctor(self.repo(before=own, code=2))
        self.assertEqual(rc, 1, out)
        self.assertIn("does not run the command guard", out)
        self.assertIn("add the factory's hooks entry", out)
        self.assertNotIn("put its hooks entry back", out)

    def test_fix_6_a_wider_matcher_is_accepted(self):
        for matcher in ("Bash|PowerShell", "*", ""):
            target = self.repo()
            data = self.settings(target)
            data["hooks"]["PreToolUse"][0]["matcher"] = matcher
            (target / SETTINGS).write_text(json.dumps(data))
            rc, out = self.doctor(target)
            self.assertNotIn("command guard", out, matcher)

    def test_fix_6_no_ci_mentions_no_workflow(self):
        rc, out = self.doctor(self.repo("claude-code", "--no-ci"))
        self.assertNotIn("workflow and checks match", out)
        self.assertIn("command guard matches", out)

    def test_fix_7_update_adds_both_files_to_an_existing_install(self):
        target = self.repo()
        lock = json.loads((target / lockfile.LOCK_PATH).read_text())
        for rel in (SETTINGS, GUARD):
            (target / rel).unlink()
            del lock["files"][rel]
        (target / lockfile.LOCK_PATH).write_text(json.dumps(lock))
        rc, out = run_factory("update", "--target", str(target))
        self.assertEqual(rc, 0, out)
        self.assertTrue((target / SETTINGS).is_file(), out)
        self.assertTrue((target / GUARD).is_file(), out)


class GuardTests(HarnessCase):
    def setUp(self):
        self.target = self.repo()
        self.command = self.settings(self.target)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

    def refused(self, *commands):
        for command in commands:
            rc, err = self.hook(command)
            self.assertEqual(rc, 2, command)
            self.assertIn("factory guard", err)

    def passes(self, *commands):
        for command in commands:
            self.assertEqual(self.hook(command), (0, ""), command)

    def on_main(self):
        subprocess.run(["git", "-C", str(self.target), "checkout", "-q", "-b", "main"], check=True)

    def hook(self, command):
        """Run the registered hook as Claude Code does; (exit code, stderr)."""
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.target)}
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.target))
        proc = subprocess.run(
            ["sh", "-c", self.command], input=json.dumps(event), capture_output=True, text=True, env=env
        )
        return proc.returncode, proc.stderr

    def test_4_risky_commands_are_refused(self):
        for command in (
            "git push --force origin feature",
            "git push -f",
            "git push --force-with-lease origin feature",
            "git push origin +feature",
            "git push origin main",
            "git push origin HEAD:master",
            "git -C . push origin refs/heads/main",
            "gh pr merge 3 --squash",
            "gh -R o/r pr merge",
            "gh pr review 3 --approve",
            "gh pr review -a",
            "cd x && gh pr merge",
            "true; git push origin main",
            "echo ok\ngh pr merge",
            "FOO=1 gh pr merge",
            "bash -c 'gh pr merge'",
        ):
            rc, err = self.hook(command)
            self.assertEqual(rc, 2, command)
            self.assertIn("factory guard", err)

    def test_4_a_bare_push_on_the_default_branch_is_refused(self):
        subprocess.run(["git", "-C", str(self.target), "checkout", "-q", "-b", "main"], check=True)
        for command in ("git push", "git push origin", "git push origin HEAD"):
            self.assertEqual(self.hook(command)[0], 2, command)

    def test_5_ordinary_work_passes(self):
        for command in (
            "git push",
            "git push -u origin feature",
            "git push origin feature:feature",
            "git push origin main-fix",
            "git commit -m 'merge main; gh pr merge is refused'",
            "gh pr create --title 'do not approve'",
            "gh pr view 3 && gh pr review 3 --comment -b x",
            "git merge main",
            "echo 'unbalanced",
        ):
            self.assertEqual(self.hook(command)[0], 0, command)

    def test_fix_1_a_comment_with_an_apostrophe(self):
        self.refused(
            "# don't force\ngit push --force",
            "# it's ready\ngh pr merge 3",
            "git push -f origin feature # don't",
            "gh pr merge; echo 'unbalanced",
        )
        self.passes("git status # don't run gh pr merge", "echo a#b '# gh pr merge'")

    def test_fix_2_redirections_hide_nothing(self):
        self.refused(
            "git push >/dev/null --force",
            "git push origin main 2>&1 | tail -3",
            "gh pr merge &> log.txt",
        )
        self.passes("git push origin feature 2>&1", "git status > main", "cat <<< 'gh pr merge'")
        self.on_main()
        self.refused("git push origin 2>&1", "git push 2>&1 | tail -3")

    def test_fix_3_inside_shell_constructs(self):
        for command in ("git push --force", "git push origin main", "gh pr merge", "gh pr review -a"):
            self.refused(
                "if true; then %s; fi" % command,
                "for x in a b; do %s; done" % command,
                "{ %s; }" % command,
                "! %s" % command,
                "timeout 60 %s" % command,
                "timeout -k 5 60 %s" % command,
                "sudo -E %s" % command,
                "sudo -u dev %s" % command,
                "env -i %s" % command,
                "echo $(%s)" % command,
                "echo `%s`" % command,
                'echo "$(%s)"' % command,
                "diff <(%s) x" % command,
                "bash <<EOF\n%s\nEOF" % command,
                "cat <<EOF\n$(%s)\nEOF" % command,
            )
        self.passes("echo $((1<<2))\ngit status", "echo '$(gh pr merge)'", "command -v gh")

    def test_fix_4_heredoc_text_is_not_a_command(self):
        self.passes(
            "cat > NOTES.md <<'EOF'\ngit push --force\nEOF",
            "gh pr create --body-file - <<EOF\ngh pr merge is refused\nEOF",
            "git commit -m \"$(cat <<'EOF'\nfix: don't\ngh pr merge (a person does)\nEOF\n)\"",
            "cat <<-END\n\tgh pr merge\n\tEND\necho done",
        )
        self.refused("cat <<EOF\nit's text\nEOF\ngh pr merge")

    def test_fix_5_the_branch_the_line_switches_to(self):
        other = self.target.parent / (self.target.name + "-other")
        subprocess.run(["git", "init", "-q", "-b", "feature", str(other)], check=True)
        self.addCleanup(shutil.rmtree, other)
        self.refused("git checkout -b main && git push", "git switch -c main; git push origin HEAD")
        self.on_main()
        self.passes(
            "git switch -c feat/x && git commit -m x && git push -u origin HEAD",
            "git checkout -b feat/y && git push",
            "cd ../%s && git push" % other.name,
            "git -C ../%s push" % other.name,
        )
        self.refused(
            "git checkout notes.txt && git push", "git switch -c feat/z && git switch main && git push"
        )

    def test_more_1_other_ways_to_name_the_current_branch(self):
        self.passes('git push origin "$(git branch --show-current)"', "git push origin @")
        self.on_main()
        self.refused(
            'git push origin "$(git branch --show-current)"',
            "git push -u origin `git rev-parse --abbrev-ref HEAD`",
            "git push origin @",
            "git push origin heads/main",
            'git push origin "refs/heads/$(git branch --show-current)"',
        )

    def test_more_2_a_cd_in_a_subshell_stays_there(self):
        other = self.target.parent / (self.target.name + "-main")
        subprocess.run(["git", "init", "-q", "-b", "main", str(other)], check=True)
        self.addCleanup(shutil.rmtree, other)
        self.passes("(cd ../%s && git log); git push" % other.name)
        self.on_main()
        self.refused("(cd /tmp && ls); git push", "ROOT=$(cd /tmp && pwd); git push")

    def test_more_3_branches_and_new_branch_spellings(self):
        self.refused("git push --branches origin")
        self.on_main()
        self.passes(
            "git checkout -qb x && git push",
            "git switch --create=x && git push",
            "git switch -qc x && git push",
        )

    def test_assessment_2_a_folder_the_guard_cannot_work_out(self):
        self.passes('git -C "$PWD" push', "cd - && git push")
        self.on_main()
        self.refused(
            'git -C "$PWD" push',
            "cd $PWD && git push",
            'cd "$(git rev-parse --show-toplevel)" && git push',
            "cd - && git push",
            "cd -P - && git push",
            'git -C "$OTHER" switch -c x && git push',
            '(cd "$OTHER" && git switch -c x) && git push',
            "(cd - && git checkout -b x); git push",
            'x=$(cd "$OTHER" && git switch -c x); git push',
        )
        self.passes(
            "git switch -c y && cd $PWD && git push",
            'cd "$(git rev-parse --show-toplevel)" && git switch -c feat/x && git push -u origin HEAD',
            'cd "$OTHER" && git switch -c x && git push',
        )
        subprocess.run(["git", "-C", str(self.target), "checkout", "-q", "-b", "feature"], check=True)
        self.passes('git -C "$OTHER" switch main && git push')
        self.refused(
            'cd "$PWD" && git switch main && git push',
            'cd "$(git rev-parse --show-toplevel)" && git checkout main; git push origin HEAD',
        )

    def test_fix_7_a_crashing_guard_lets_the_command_through(self):
        for stdin in ("not json", "{}", '{"tool_input": {"command": 3}}'):
            proc = subprocess.run(
                [sys.executable, "-I", str(self.target / GUARD)], input=stdin, capture_output=True, text=True
            )
            self.assertEqual(proc.returncode, 0, stdin)
            self.assertIn("not checked", proc.stderr)

    def test_5_a_missing_script_lets_the_command_through(self):
        (self.target / GUARD).unlink()
        self.assertEqual(self.hook("gh pr merge")[0], 0)


if __name__ == "__main__":
    unittest.main()
