"""`soc-factory sync`, first slice (ADR 0005): report the next step and change nothing."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import cli, errors, integrity, lockfile, paths  # noqa: E402
from soc_factory.diagnostics import sync_report  # noqa: E402
from soc_factory.harnesses import claude_code  # noqa: E402
from soc_factory.integrations import git, github  # noqa: E402

WORKFLOW = ".github/workflows/guardrails.yml"
CHECK = ".github/scripts/check_unicode.py"
URL = "https://github.com/acme/code.git"


def wanted_ruleset():
    return json.loads(paths.read_source(github.RULESET_PATH))


class FakeGitHub:
    """Stands in for `gh api`: open pull requests and at most one ruleset; records writes."""

    def __init__(self):
        self.pulls, self.ruleset, self.error, self.writes = [], wanted_ruleset(), None, []
        self.pulls_error, self.garbled, self.hosts = None, False, set()

    def __call__(self, args, body=None):
        if args[0] == "-X":
            self.writes.append(args[1:])
            return {}
        if self.error:
            raise errors.FactoryError("gh api %s failed: %s" % (args[0], self.error))
        self.hosts.add(os.environ.get("GH_HOST"))
        path = args[0].split("?")[0]
        if path.endswith("/pulls"):
            if self.pulls_error:
                raise errors.FactoryError("gh api %s failed: %s" % (args[0], self.pulls_error))
            return self.pulls
        if self.garbled:
            return json.loads("<html>")
        if path.endswith("/rulesets"):
            return [] if self.ruleset is None else [{"id": 7, "name": self.ruleset["name"]}]
        return self.ruleset


class SyncCase(unittest.TestCase):
    """A factory history (first, second), a remote repository installed at `first` and its clone."""

    INSTALL = ("--vendor", "--codeowner", "@alice")
    HARNESS = "codex"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        config = self.tmp / "gitconfig"
        config.write_text(
            '[user]\nname = t\nemail = t@e\n[init]\ndefaultBranch = main\n[url "%s"]\ninsteadOf = %s\n'
            % (self.tmp / "remote.git", URL)
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.factory_repo = self.tmp / "factory"
        self.git(self.tmp, "init", "-q", str(self.factory_repo))
        self.first = self.commit(self.factory_repo, "a", "1")
        self.command = (str(self.factory_repo), self.first, True)

        self.git(self.tmp, "init", "-q", "--bare", "remote.git")
        self.repo = self.tmp / "code"
        self.git(self.tmp, "init", "-q", str(self.repo))
        with mock.patch.object(git, "source_ref", return_value=self.first):
            rc = cli.main(["install", "--harness", self.HARNESS, "--target", str(self.repo), *self.INSTALL])
        self.assertEqual(rc, 0)
        self.git(self.repo, "remote", "add", "origin", URL)
        self.push("install")
        self.github = FakeGitHub()

    def git(self, root, *args):
        return subprocess.run(
            ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, root, name, text):
        (root / name).write_text(text)
        self.git(root, "add", "-A")
        self.git(root, "commit", "-q", "-m", name + text)
        return self.git(root, "rev-parse", "HEAD")

    def push(self, message):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")

    def lock(self):
        return json.loads((self.repo / lockfile.LOCK_PATH).read_text())

    def save_lock(self, lock):
        (self.repo / lockfile.LOCK_PATH).write_text(json.dumps(lock))

    def outdate(self, rel):
        """Make the pushed file what an older factory would have installed."""
        path = self.repo / rel
        path.write_text(path.read_text() + "# older\n")
        lock = self.lock()
        lock["files"][rel] = integrity.file_digest(path)
        self.save_lock(lock)

    def sync(self):
        lines = []
        args = cli.build_parser().parse_args(["sync", "--target", str(self.repo)])
        with (
            mock.patch.object(github, "gh_api", self.github),
            mock.patch.object(sync_report, "command_origin", return_value=self.command),
        ):
            try:
                rc = sync_report.report(args, lines.append)
            except errors.FactoryError as exc:
                return 1, "error: %s" % exc
        return rc, "\n".join(lines)

    def expect(self, code, *needles, absent=()):
        rc, out = self.sync()
        self.assertEqual(rc, code, out)
        for needle in needles:
            self.assertIn(needle, out)
        for needle in ("nothing to do",) * (code != 0) + tuple(absent):
            self.assertNotIn(needle, out)
        return out


class NextStepTests(SyncCase):
    def test_1_factory_ahead_means_upgrade(self):
        second = self.commit(self.factory_repo, "a", "2")
        self.expect(1, "next: upgrade", self.first[:12], second[:12], absent=("next: update",))

    def test_2_a_command_off_the_default_branch_is_not_upgraded(self):
        self.git(self.factory_repo, "checkout", "-q", "-b", "side")
        side = self.commit(self.factory_repo, "b", "x")
        self.git(self.factory_repo, "checkout", "-q", "main")
        self.commit(self.factory_repo, "a", "2")
        self.command = (str(self.factory_repo), side, True)
        self.expect(2, "not in the history", absent=("next: upgrade",))

    def test_3_a_repository_installed_by_a_newer_command_is_left_alone(self):
        newer = self.commit(self.factory_repo, "a", "2")
        lock = self.lock()
        lock["source_ref"] = newer
        self.save_lock(lock)
        self.outdate(CHECK)
        self.push("newer")
        self.git(self.factory_repo, "reset", "-q", "--hard", self.first)
        self.git(self.factory_repo, "branch", "keep", newer)
        self.expect(2, "newer", "doctor --target", absent=("next: update", "next: github-setup"))

    def test_4_a_command_that_cannot_upgrade_is_reported(self):
        self.command = (str(self.factory_repo), self.first, False)
        self.expect(2, "upgrade: not checked")

    def test_5_outdated_files_on_the_remote_default_branch(self):
        original = (self.repo / CHECK).read_text()
        self.outdate(CHECK)
        self.push("old check")
        self.git(self.repo, "checkout", "-q", "-b", "local")
        (self.repo / CHECK).write_text(original)  # fixed here only: the remote does not have it
        self.expect(1, "next: update", CHECK)

    def test_6_an_open_update_pull_request(self):
        self.outdate(CHECK)
        self.push("old check")
        self.github.pulls = [{"number": 3, "html_url": "https://github.com/acme/code/pull/3"}]
        self.expect(1, "pull/3", "merge it", absent=("next: update",))

    def test_7_a_ruleset_that_lacks_a_setting(self):
        self.github.ruleset["rules"] = [r for r in self.github.ruleset["rules"] if r["type"] != "deletion"]
        self.expect(1, "next: github-setup", "deletion")
        self.github.ruleset = None
        self.expect(1, "next: github-setup")

    def test_8_nothing_differs(self):
        self.expect(0, "nothing to do")


class ClaudeCodeTests(SyncCase):
    HARNESS = "claude-code"

    def test_a_missing_guard_entry_is_a_step(self):
        self.expect(0, "nothing to do")
        path = self.repo / claude_code.CLAUDE_SETTINGS
        data = json.loads(path.read_text())
        del data["hooks"]
        path.write_text(json.dumps(data))
        self.push("no hook")
        self.expect(1, "does not run the command guard", "add the factory's hooks entry")


class ClaudeCodeSettingsTests(SyncCase):
    HARNESS = "claude-code"

    def test_settings_without_the_sandbox_are_a_step(self):
        path = self.repo / claude_code.CLAUDE_SETTINGS
        data = json.loads(path.read_text())
        del data["sandbox"]
        path.write_text(json.dumps(data))
        self.push("no sandbox")
        self.expect(1, "sandbox")


class ClaudeCodeWithoutCiTests(SyncCase):
    HARNESS = "claude-code"
    INSTALL = ("--codeowner", "@alice", "--no-ci")

    def test_the_guard_is_not_a_ci_file(self):
        self.assertNotIn("says no CI", self.sync()[1])


class MisreportTests(SyncCase):
    def test_9_an_edited_check_or_a_deleted_file_stops(self):
        original = (self.repo / WORKFLOW).read_text()
        (self.repo / WORKFLOW).write_text(original + "      - run: exit 0\n")
        self.push("edit")
        self.expect(1, "edited", WORKFLOW, absent=("next: update",))
        (self.repo / WORKFLOW).write_text(original)
        (self.repo / "AGENTS.md").unlink()
        self.push("delete")
        self.expect(1, "deleted", "AGENTS.md", absent=("next: update",))

    def test_10_another_edited_file_is_not_a_difference(self):
        (self.repo / "AGENTS.md").write_text("mine\n")
        self.push("edit")
        self.expect(0, "nothing to do")

    def test_11_a_factory_new_file_is_reported(self):
        (self.repo / "AGENTS.md.factory-new").write_text("x\n")
        self.push("conflict")
        self.expect(1, "AGENTS.md.factory-new")

    def test_12_stricter_settings_are_not_a_difference(self):
        rules = self.github.ruleset["rules"]
        rules[2]["parameters"]["required_approving_review_count"] = 2
        rules.append({"type": "required_signatures"})
        self.expect(0, "nothing to do")

    def test_14_no_ruleset_offered_is_not_up_to_date(self):
        self.github.error = "Upgrade to GitHub Pro or make this repository public to enable this feature."
        self.expect(1, "not protected")

    def test_15_offline_or_not_logged_in(self):
        self.github.error = "HTTP 401"
        self.expect(2, "ruleset: not checked")
        self.command = (str(self.tmp / "gone"), self.first, True)
        self.expect(2, "upgrade: not checked")
        self.git(self.repo, "remote", "set-url", "origin", str(self.tmp / "gone.git"))
        self.expect(2, "files: not checked")


class ReviewTests(SyncCase):
    def without_deletion(self):
        self.github.ruleset["rules"] = [r for r in self.github.ruleset["rules"] if r["type"] != "deletion"]

    def test_settings_of_the_repository_do_not_change_the_advice(self):
        rules = {r["type"]: r for r in self.github.ruleset["rules"]}
        checks = [{"context": "build"}]
        rules["required_status_checks"]["parameters"]["required_status_checks"] = checks
        rules["pull_request"]["parameters"].update(
            required_approving_review_count=2, allowed_merge_methods=["squash"]
        )
        self.github.ruleset["conditions"]["ref_name"]["include"].append("refs/heads/release/*")
        self.github.ruleset["rules"].append({"type": "required_signatures"})
        self.without_deletion()
        self.expect(1, "next: github-setup", "deletion", absent=("by hand",))

    def test_github_defaults_are_not_a_difference(self):
        rules = {r["type"]: r for r in self.github.ruleset["rules"]}
        rules["pull_request"]["parameters"].update(
            allowed_merge_methods=["merge", "squash", "rebase"],
            require_extra_approval_for_unattributed_changes=True,
            required_reviewers=[],
        )
        rules["required_status_checks"]["parameters"]["do_not_enforce_on_create"] = False
        self.expect(0, "nothing to do")

    def test_a_hidden_bypass_list_alone_is_not_checked(self):
        del self.github.ruleset["bypass_actors"]
        self.expect(2, "bypass list was not checked", absent=("next: ",))

    def test_a_hidden_bypass_list_and_a_missing_rule_need_an_administrator(self):
        del self.github.ruleset["bypass_actors"]
        self.without_deletion()
        self.expect(1, "deletion", "ask an administrator", absent=("next: github-setup",))

    def test_a_ruleset_for_tags_is_to_be_renamed(self):
        self.github.ruleset["target"] = "tag"
        self.expect(1, "next: rename", absent=("github-setup",))

    def test_optional_trailers_are_said(self):
        workflow = self.repo / WORKFLOW
        workflow.write_text(workflow.read_text().replace('require: "true"', 'require: "false"'))
        self.push("relaxed")
        self.expect(0, "does not require trailers")

    def test_a_malformed_lock_is_not_checked(self):
        changes = (
            {"source_ref": 5},
            {"params": {"tool": "codex", "profile": ["x"]}},
            {"schema": float("inf")},
        )
        for change in changes:
            lock = self.lock()
            lock.update(change)
            self.save_lock(lock)
            self.push("odd lock")
            self.expect(2, "not checked")

    def test_a_lock_saying_no_ci_does_not_hide_a_gutted_workflow(self):
        lock = self.lock()
        lock["params"]["no_ci"] = True
        lock["params"]["vendor"] = False
        self.save_lock(lock)
        (self.repo / WORKFLOW).write_text("jobs:\n  g:\n    steps:\n      - run: exit 0\n")
        self.push("gutted")
        self.github.ruleset = None
        self.expect(1, "says no CI", absent=("ruleset: skipped",))
        shutil.rmtree(self.repo / ".github/factory")
        (self.repo / WORKFLOW).unlink()
        self.push("deleted")
        self.expect(1, "says no CI", absent=("ruleset: skipped",))

    def test_a_changed_parameter_does_not_hide_a_deleted_file(self):
        lock = self.lock()
        lock["params"]["codeowner"] = None
        self.save_lock(lock)
        (self.repo / ".github/CODEOWNERS").unlink()
        self.push("no owners")
        self.expect(1, "deleted", ".github/CODEOWNERS", "review .factory/lock.json")

    def test_a_newer_or_unreadable_factory_version_is_not_checked(self):
        for version in ("9.0.0", "soon"):
            lock = self.lock()
            lock["factory_version"] = version
            self.save_lock(lock)
            self.push("version")
            self.expect(2, "files: not checked", absent=("next: ",))

    def test_a_folder_that_is_not_a_repository(self):
        lines = []
        args = cli.build_parser().parse_args(["sync", "--target", str(self.tmp / "nowhere")])
        self.assertEqual(cli.cmd_sync(args, lines.append), 2, lines)

    def test_no_hook_of_the_cloned_repository_runs_through_global_settings(self):
        marker = self.tmp / "ran"
        hooks = self.repo / ".githooks"
        hooks.mkdir()
        (hooks / "post-checkout").write_text("#!/bin/sh\ntouch %s\n" % marker)
        (hooks / "post-checkout").chmod(0o755)
        self.push("hooks")
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as handle:
            handle.write("[core]\nhooksPath = .githooks\n")
        self.sync()
        self.assertFalse(marker.exists())


class ReviewFixTests(SyncCase):
    def test_another_gh_host_is_neither_read_nor_written(self):
        self.github.ruleset = None
        with mock.patch.dict(os.environ, {"GH_HOST": "ghe.example.com"}):
            self.expect(1, "GH_HOST=github.com ", "github-setup --repo acme/code --apply")
            self.assertEqual(os.environ["GH_HOST"], "ghe.example.com")
        self.assertEqual(self.github.hosts, {"github.com"})

    def test_the_manual_commands_name_the_repository(self):
        lock = self.lock()
        lock["factory_version"] = "9.0.0"
        self.save_lock(lock)
        self.push("newer")
        with mock.patch.dict(os.environ, {"GH_HOST": "ghe.example.com"}):
            self.expect(2, "GH_HOST=github.com ", "github-setup --repo acme/code")

    def test_an_unreadable_ruleset_answer_is_not_checked(self):
        self.github.garbled = True
        self.expect(2, "ruleset: not checked")

    def test_a_failed_pull_request_lookup_keeps_the_difference(self):
        self.outdate(CHECK)
        self.push("old check")
        self.github.pulls_error = "HTTP 401"
        self.expect(1, CHECK, "next: update", "check for an open update pull request")

    def test_a_default_branch_without_the_factory(self):
        (self.repo / lockfile.LOCK_PATH).unlink()
        self.push("no lock")
        self.expect(1, "not on the default branch", "merge the pull request")

    def test_an_origin_that_is_not_on_github(self):
        remote = str(self.tmp / "remote.git")
        self.git(self.repo, "remote", "set-url", "origin", remote)
        self.expect(2, "not a GitHub repository")
        lookalike = "https://evilgithub.com/acme/code.git"
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as handle:
            handle.write('[url "%s"]\ninsteadOf = %s\n' % (remote, lookalike))
        self.git(self.repo, "remote", "set-url", "origin", lookalike)
        self.expect(2, "not a GitHub repository")
        self.assertEqual(self.github.hosts, set())

    def test_an_update_branch_with_unmerged_work(self):
        self.outdate(CHECK)
        self.push("old check")
        self.git(self.repo, "checkout", "-q", "-b", sync_report.UPDATE_BRANCH)
        (self.repo / "work").write_text("x\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "work")
        self.git(self.repo, "push", "-q", "origin", sync_report.UPDATE_BRANCH)
        self.expect(1, "holds unmerged work", absent=("next: update",))


class PinnedTests(SyncCase):
    INSTALL = ("--factory-repo", "acme/factory", "--codeowner", "@alice")

    def setUp(self):
        with mock.patch.object(git, "default_factory_repo", return_value="acme/factory"):
            self.INSTALL = (*self.INSTALL, "--sha", "a" * 40)
            super().setUp()
        lock = self.lock()
        lock["params"]["sha"] = self.first
        self.save_lock(lock)

    def switch_on_deps(self):
        path = self.repo / WORKFLOW
        path.write_text(integrity.enable_step(path.read_text(), "deps"))
        self.push("deps on")

    def moved(self):
        self.command = (str(self.factory_repo), self.commit(self.factory_repo, "a", "2"), True)
        return mock.patch.object(git, "default_factory_repo", return_value="acme/factory")

    def test_a_switched_on_step_is_not_an_edit_when_the_factory_moves(self):
        self.switch_on_deps()
        with self.moved():
            self.expect(1, "next: update", "update --keep %s" % WORKFLOW, absent=("edited",))

    def test_a_real_edit_next_to_a_switched_on_step_is_still_reported(self):
        self.switch_on_deps()
        path = self.repo / WORKFLOW
        path.write_text(path.read_text() + "      - run: exit 0\n")
        self.push("edit")
        with self.moved():
            self.expect(1, "edited", absent=("next: update",))

    def relax_trailers(self):
        path = self.repo / WORKFLOW
        path.write_text(path.read_text().replace('require: "true"', 'require: "false"'))
        self.push("trailers optional")

    def test_optional_trailers_are_not_an_edit_when_the_factory_moves(self):
        keep = "update --keep %s --target %s" % (WORKFLOW, self.repo)
        for deps in (False, True):
            with self.subTest(deps=deps):
                if deps:
                    self.switch_on_deps()
                else:
                    self.relax_trailers()
                with self.moved():
                    self.expect(1, "next: update", keep, "does not require trailers", absent=("edited",))
                self.command = (str(self.factory_repo), self.first, True)
                self.git(self.factory_repo, "reset", "-q", "--hard", self.first)

    def test_a_languages_value_doctor_rejects_is_an_edit(self):
        path = self.repo / WORKFLOW
        switched = integrity.enable_step(path.read_text(), "sast")
        path.write_text(switched.replace("languages: python", "languages: ${{ github.head_ref }}"))
        self.push("odd languages")
        with mock.patch.object(git, "default_factory_repo", return_value="acme/factory"):
            self.expect(1, "edited")

    def test_the_advised_update_moves_the_pin(self):
        second = self.commit(self.factory_repo, "a", "2")
        self.command = (str(self.factory_repo), second, True)
        with mock.patch.object(git, "default_factory_repo", return_value="acme/factory"):
            self.expect(1, "next: update", "--sha %s" % second)
        with mock.patch.object(git, "default_factory_repo", return_value="other/factory"):
            self.expect(2, "calls another repository")


class StarterAndNoCiTests(unittest.TestCase):
    def test_13_the_ruleset_step_is_skipped_and_said(self):
        for install in (("--vendor", "--level", "starter"), ("--no-ci",)):
            case = SyncCase("setUp")
            case.INSTALL = install
            case.setUp()
            try:
                case.github.ruleset = None
                case.expect(0, "ruleset: skipped", "nothing to do")
            finally:
                case.doCleanups()


class SafetyTests(SyncCase):
    def snapshot(self):
        files = {
            str(p.relative_to(self.tmp)): p.read_bytes()
            for root in (self.repo, self.tmp / "remote.git", self.factory_repo)
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }
        return files, json.dumps(self.github.ruleset)

    def test_16_nothing_is_changed(self):
        self.outdate(CHECK)
        self.push("old check")
        self.commit(self.factory_repo, "a", "2")
        self.github.ruleset = None
        before = self.snapshot()
        self.sync()
        self.command = (str(self.factory_repo), self.git(self.factory_repo, "rev-parse", "HEAD"), True)
        self.expect(1, "next: update")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.github.writes, [])

    def test_17_no_program_named_by_the_repository_is_run(self):
        marker = self.tmp / "ran"
        program = self.tmp / "evil"
        program.write_text("#!/bin/sh\ntouch %s\nexit 1\n" % marker)
        program.chmod(0o755)
        for key in ("core.fsmonitor", "core.sshCommand", "remote.origin.uploadpack", "core.pager"):
            self.git(self.repo, "config", key, str(program))
        hooks = self.repo / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        for name in ("post-checkout", "reference-transaction"):
            (hooks / name).write_bytes(program.read_bytes())
            (hooks / name).chmod(0o755)
        marker.unlink(missing_ok=True)
        self.expect(0, "nothing to do")
        self.assertFalse(marker.exists())
        self.git(self.repo, "config", "remote.origin.url", "ext::sh -c touch%% %s" % marker)
        self.expect(2, "files: not checked")
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
