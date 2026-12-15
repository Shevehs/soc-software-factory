import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import check_protected_tests as pt  # noqa: E402
import check_trailers as tr  # noqa: E402
import doctor  # noqa: E402
import factory  # noqa: E402

SHA1 = "a" * 40
SHA2 = "b" * 40


def quiet_main(argv):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return factory.main(argv)


def run(*argv):
    lines = []
    names = ("cmd_install", "cmd_update", "cmd_verify", "cmd_doctor", "cmd_init")
    orig = [getattr(factory, name) for name in names]
    try:
        for name in names:
            fn = getattr(factory, name)
            setattr(factory, name, lambda a, log=None, _fn=fn: _fn(a, lines.append))
        # rebuild parser so set_defaults binds the patched functions
        args = factory.build_parser().parse_args(list(argv))
        return args.func(args), lines
    finally:
        for name, fn in zip(names, orig):
            setattr(factory, name, fn)


class FactoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def install(self, *extra, tool="claude-code", sha=SHA1):
        return run(
            "install",
            "--tool",
            tool,
            "--target",
            str(self.target),
            "--factory-repo",
            "acme/soc-software-factory",
            "--sha",
            sha,
            *extra,
        )

    def test_install_claude_code(self):
        rc, _ = self.install()
        self.assertEqual(rc, 0)
        self.assertEqual((self.target / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertIn("claude-code", (self.target / "AGENTS.md").read_text())
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertIn("acme/soc-software-factory/.github/actions/trailers@" + SHA1, workflow)
        self.assertNotIn("<SHA>", workflow)
        self.assertNotIn("OWNER/", workflow)
        self.assertRegex(workflow, r'trailers@\w+\n\s+with:\n\s+require: "true"')
        lock = json.loads((self.target / ".factory/lock.json").read_text())
        # The exact list of what is shipped: add each new skill or sub-agent here (assets/skills/README.md).
        self.assertEqual(
            set(lock["files"]),
            {
                "AGENTS.md",
                "CLAUDE.md",
                ".claude/hooks/guard.py",
                ".claude/settings.json",
                ".claude/skills/soc-factory/SKILL.md",
                ".claude/skills/plan-change/SKILL.md",
                ".claude/skills/specify-change/SKILL.md",
                ".claude/skills/check-dependency/SKILL.md",
                ".claude/skills/fix-finding/SKILL.md",
                ".claude/skills/crypto-inventory/SKILL.md",
                ".claude/agents/review-change.md",
                ".github/pull_request_template.md",
                ".github/workflows/guardrails.yml",
                ".factory/policy.json",
            },
        )
        self.assertNotIn("{{", workflow)
        policy = json.loads((self.target / ".factory/policy.json").read_text())
        self.assertEqual(policy["policy_version"], 1)
        self.assertEqual(policy["minimum_class"], [])  # the factory's own paths live in its shared policy

    def test_adapters_differ_per_tool(self):
        self.install(tool="copilot")
        self.assertTrue((self.target / ".github/copilot-instructions.md").exists())
        self.assertFalse((self.target / "CLAUDE.md").exists())

    def test_rejects_unpinned_or_missing_ci_params(self):
        for sha in ("main", "v1.0", "abc123"):
            rc = quiet_main(
                [
                    "install",
                    "--tool",
                    "codex",
                    "--target",
                    str(self.target),
                    "--factory-repo",
                    "acme/f",
                    "--sha",
                    sha,
                ]
            )
            self.assertEqual(rc, 1, sha)
        with (
            mock.patch.object(factory, "default_factory_repo", return_value=None),
            mock.patch.object(factory, "source_ref", return_value="unknown"),
        ):
            rc = quiet_main(["install", "--tool", "codex", "--target", str(self.target), "--pinned-actions"])
        self.assertEqual(rc, 1)
        self.assertFalse((self.target / ".factory").exists())

    def test_target_defaults_to_the_repository_you_are_in(self):
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)
        nested = self.target / "src"
        nested.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(nested)
        rc, lines = run("install", "--harness", "codex")
        self.assertEqual(rc, 0)
        self.assertTrue((self.target / ".factory/lock.json").is_file())
        self.assertFalse((nested / ".factory").exists())
        self.assertIn("target: %s" % self.target.resolve(), lines)
        for command in ("update", "verify"):
            self.assertEqual(quiet_main([command]), 0, command)

    def test_target_is_required_outside_a_repository_and_in_the_factory(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.target)
        self.assertEqual(quiet_main(["install", "--harness", "codex"]), 1)
        self.assertFalse((self.target / ".factory").exists())
        os.chdir(factory.ROOT)
        self.assertEqual(quiet_main(["install", "--harness", "codex", "--dry-run"]), 1)

    def test_init_prints_commands_with_the_defaulted_target(self):
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.target)
        rc, lines = run("init", "--harness", "codex")
        self.assertEqual(rc, 0)
        root = str(self.target.resolve())
        self.assertTrue(any("git -C %s add" % shlex.quote(root) in line for line in lines), lines)

    def test_defaulted_target_is_never_a_factory_copy_or_the_home_folder(self):
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.target)
        with mock.patch.object(factory.Path, "home", return_value=self.target):
            self.assertEqual(quiet_main(["install", "--harness", "codex"]), 1)
        (self.target / "scripts").mkdir()
        (self.target / "scripts/factory.py").write_text("")
        (self.target / "assets/templates").mkdir(parents=True)
        self.assertEqual(quiet_main(["install", "--harness", "codex"]), 1)
        self.assertFalse((self.target / ".factory").exists())

    def test_checks_are_copied_by_default(self):
        rc, _ = run("install", "--harness", "codex", "--target", str(self.target))
        self.assertEqual(rc, 0)
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertIn("./.github/factory/actions/trailers", workflow)
        self.assertTrue((self.target / ".github/scripts/check_trailers.py").is_file())

    def test_refuses_a_lock_written_by_a_newer_factory(self):
        self.install()
        lock_file = self.target / ".factory/lock.json"
        lock = json.loads(lock_file.read_text())
        self.assertEqual(lock["schema"], factory.LOCK_SCHEMA)
        lock_file.write_text(json.dumps({**lock, "schema": factory.LOCK_SCHEMA + 1}))
        for command in ("update", "verify", "doctor"):
            self.assertEqual(quiet_main([command, "--target", str(self.target)]), 1, command)

    def test_update_refuses_to_downgrade(self):
        self.install()
        lock_file = self.target / ".factory/lock.json"
        lock = json.loads(lock_file.read_text())
        lock_file.write_text(json.dumps({**lock, "factory_version": "99.0.0"}))
        before = lock_file.read_text()
        self.assertEqual(quiet_main(["update", "--target", str(self.target)]), 1)
        self.assertEqual(lock_file.read_text(), before)
        self.assertEqual(quiet_main(["update", "--target", str(self.target), "--allow-downgrade"]), 0)

    def test_update_reads_a_lock_without_schema(self):
        self.install()
        lock_file = self.target / ".factory/lock.json"
        lock = json.loads(lock_file.read_text())
        del lock["schema"]
        lock_file.write_text(json.dumps(lock))
        self.assertEqual(quiet_main(["update", "--target", str(self.target)]), 0)

    def test_dev_version_comes_before_its_release(self):
        self.assertLess(factory.version_key("0.1.0-dev"), factory.version_key("0.1.0"))
        self.assertLess(factory.version_key("0.9.0"), factory.version_key("0.10.0-dev"))
        with self.assertRaises(factory.FactoryError):
            factory.version_key("latest")

    def test_copy_and_pin_cannot_be_asked_together(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            factory.build_parser().parse_args(
                ["install", "--harness", "codex", "--target", "x", "--vendor", "--pinned-actions"]
            )

    def test_packaged_source_is_the_recorded_commit_then_the_install_record(self):
        with (
            mock.patch.object(factory, "PACKAGED", True),
            mock.patch.object(factory, "ROOT", self.target),
            mock.patch.object(
                factory, "install_record", return_value=("https://github.com/acme/f", "d" * 40)
            ),
        ):
            self.assertEqual(factory.source_ref(), "d" * 40)
            self.assertEqual(factory.default_factory_repo(), "acme/f")
            (self.target / "COMMIT").write_text("e" * 40 + "\n")
            (self.target / "VERSION").write_text("0.1.0-dev\n")
            self.assertEqual(factory.source_ref(), "e" * 40)
            self.assertEqual(factory.cli(), "soc-factory")

    def upgrade(self, record, *extra, returncode=0):
        done = subprocess.CompletedProcess([], returncode)
        with (
            mock.patch.object(factory, "PACKAGED", True),
            mock.patch.object(factory, "install_record", return_value=record),
            mock.patch.object(factory, "git", return_value="f" * 40 + "\tHEAD"),
            mock.patch.object(factory, "version_line", return_value="v"),
            mock.patch.object(factory.subprocess, "run", return_value=done) as ran,
        ):
            out = io.StringIO()
            with contextlib.redirect_stderr(io.StringIO()):
                args = factory.build_parser().parse_args(["upgrade", *extra])
                try:
                    rc = factory.cmd_upgrade(args, lambda line: out.write(line + "\n"))
                except factory.FactoryError as exc:
                    return 1, str(exc), ran
        return rc, out.getvalue(), ran

    def test_upgrade_installs_the_head_or_the_given_commit(self):
        record = ("https://u:secret@github.com/acme/f", "d" * 40)
        rc, out, ran = self.upgrade(record)
        self.assertEqual(rc, 0)
        self.assertEqual(ran.call_args[0][0][-1], "git+%s@%s" % (record[0], "f" * 40))
        self.assertNotIn("secret", out)
        rc, _, ran = self.upgrade(record, "--to", "a" * 40)
        self.assertEqual(ran.call_args[0][0][-1], "git+%s@%s" % (record[0], "a" * 40))
        for extra in (["--dry-run"], ["--to", "d" * 40]):
            rc, _, ran = self.upgrade(record, *extra)
            self.assertEqual((rc, ran.called), (0, False), extra)

    def test_upgrade_refuses_a_branch_a_failure_and_a_non_git_install(self):
        record = ("https://github.com/acme/f", "d" * 40)
        rc, _, ran = self.upgrade(record, "--to", "main")
        self.assertEqual((rc, ran.called), (1, False))
        self.assertEqual(self.upgrade(record, returncode=2)[0], 1)
        rc, message, ran = self.upgrade(("file:///tmp/clone", ""))
        self.assertEqual((rc, ran.called), (1, False))
        self.assertIn("installed from git", message)

    def test_factory_repo_and_sha_default_to_the_checkout(self):
        with (
            mock.patch.object(factory, "default_factory_repo", return_value="acme/f"),
            mock.patch.object(factory, "source_ref", return_value="c" * 40),
        ):
            rc, lines = run("install", "--harness", "codex", "--target", str(self.target), "--pinned-actions")
        self.assertEqual(rc, 0)
        self.assertTrue(any("--factory-repo acme/f" in line for line in lines))
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertIn("acme/f/.github/actions/trailers@" + "c" * 40, workflow)

    def test_remote_urls_are_parsed(self):
        for url in (
            "https://github.com/Shevehs/soc-software-factory.git",
            "git@github.com:Shevehs/soc-software-factory.git",
            "https://github.com/Shevehs/soc-software-factory",
        ):
            self.assertEqual(factory.REMOTE_RE.search(url).groups(), ("Shevehs", "soc-software-factory"), url)
        self.assertIsNone(factory.REMOTE_RE.search("https://example.com/a/b.git"))

    def test_accepts_sha256_object_ids(self):
        rc, _ = self.install(sha="d" * 64)
        self.assertEqual(rc, 0)

    def test_no_ci(self):
        rc = quiet_main(["install", "--tool", "codex", "--target", str(self.target), "--no-ci"])
        self.assertEqual(rc, 0)
        self.assertFalse((self.target / ".github/workflows").exists())

    def test_dry_run_writes_nothing(self):
        rc, lines = self.install("--dry-run")
        self.assertEqual(rc, 0)
        self.assertTrue(lines)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_existing_file_is_never_overwritten(self):
        (self.target / "AGENTS.md").write_text("mine\n")
        rc, _ = self.install()
        self.assertEqual(rc, 2)
        self.assertEqual((self.target / "AGENTS.md").read_text(), "mine\n")
        self.assertTrue((self.target / "AGENTS.md.factory-new").exists())
        lock = json.loads((self.target / ".factory/lock.json").read_text())
        self.assertNotIn("AGENTS.md", lock["files"])

    def test_install_twice_is_refused(self):
        self.install()
        rc = quiet_main(["install", "--tool", "claude-code", "--target", str(self.target), "--no-ci"])
        self.assertEqual(rc, 1)

    def test_verify_detects_drift(self):
        self.install()
        self.assertEqual(run("verify", "--target", str(self.target))[0], 0)
        (self.target / "AGENTS.md").write_text("changed\n")
        rc, lines = run("verify", "--target", str(self.target))
        self.assertEqual(rc, 1)
        self.assertIn("modified AGENTS.md", lines)
        (self.target / "CLAUDE.md").unlink()
        self.assertIn("missing  CLAUDE.md", run("verify", "--target", str(self.target))[1])

    def test_update_bumps_sha_and_keeps_local_edits(self):
        self.install()
        (self.target / "AGENTS.md").write_text("edited locally\n")
        rc, _ = run("update", "--target", str(self.target), "--sha", SHA2)
        self.assertEqual(rc, 0)  # AGENTS.md template did not change, so no conflict
        self.assertEqual((self.target / "AGENTS.md").read_text(), "edited locally\n")
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertIn("@" + SHA2, workflow)
        self.assertNotIn("@" + SHA1, workflow)

    def test_update_conflict_on_locally_modified_changed_file(self):
        self.install()
        path = self.target / ".github/workflows/guardrails.yml"
        path.write_text(path.read_text() + "# local\n")
        rc, _ = run("update", "--target", str(self.target), "--sha", SHA2)
        self.assertEqual(rc, 2)
        self.assertIn("# local", path.read_text())
        self.assertIn("@" + SHA2, (path.parent / "guardrails.yml.factory-new").read_text())

    def test_codeowners_opt_in(self):
        self.install("--with-codeowners", "acme")
        text = (self.target / ".github/CODEOWNERS").read_text()
        self.assertIn("@acme/test-owners", text)
        self.assertNotIn("@ORG/", text)

    def test_single_codeowner_covers_profile_files_with_a_specific_rule(self):
        self.install("--codeowner", "@alice", "--profile", "python", tool="codex")
        text = (self.target / ".github/CODEOWNERS").read_text()
        self.assertNotIn("@ORG", text)
        self.assertNotIn("CLAUDE.md", text)
        rules = pt.parse_codeowners(text)
        for path in (
            "tests/test_a.py",
            "ruff.toml",
            "Makefile",
            ".github/workflows/guardrails.yml",
            "AGENTS.md",
        ):
            self.assertEqual(pt.owners_for(path, rules), ["@alice"], path)

    def test_codeowners_lines_follow_the_installed_files(self):
        self.install("--codeowner", "@alice")
        text = (self.target / ".github/CODEOWNERS").read_text()
        self.assertIn("/CLAUDE.md", text)
        self.assertNotIn("ruff.toml", text)

    def test_org_codeowners_also_get_profile_lines(self):
        self.install("--with-codeowners", "acme", "--profile", "python", tool="codex")
        text = (self.target / ".github/CODEOWNERS").read_text()
        self.assertIn("/ruff.toml", text)
        self.assertIn("@acme/security-owners", text)
        self.assertNotIn("CLAUDE.md", text)

    def test_invalid_codeowner_is_rejected(self):
        for argv in (
            ["--codeowner", "alice"],
            ["--codeowner", "@a b"],
            ["--codeowner", "@alice\n"],
            ["--codeowner", "@alice", "--with-codeowners", "acme"],
        ):
            rc = quiet_main(["install", "--tool", "codex", "--target", str(self.target), "--no-ci"] + argv)
            self.assertEqual(rc, 1, argv)

    def test_refuses_dangling_symlink_destination(self):
        outside = self.target / "outside"
        outside.mkdir()
        repo = self.target / "repo"
        repo.mkdir()
        os.symlink(str(outside / "victim"), str(repo / "CLAUDE.md"))
        with self.assertRaises(factory.FactoryError):
            run("install", "--tool", "claude-code", "--target", str(repo), "--no-ci")
        self.assertFalse((outside / "victim").exists())

    def test_factory_new_symlink_is_not_followed(self):
        outside = self.target / "victim"
        outside.write_text("precious\n")
        repo = self.target / "repo"
        repo.mkdir()
        (repo / "AGENTS.md").write_text("mine\n")
        os.symlink(str(outside), str(repo / "AGENTS.md.factory-new"))
        with self.assertRaises(factory.FactoryError):
            run("install", "--tool", "codex", "--target", str(repo), "--no-ci")
        self.assertEqual(outside.read_text(), "precious\n")

    def test_symlinked_directory_is_refused(self):
        outside = self.target / "elsewhere"
        outside.mkdir()
        repo = self.target / "repo"
        repo.mkdir()
        os.symlink(str(outside), str(repo / ".github"))
        with self.assertRaises(factory.FactoryError):
            run(
                "install",
                "--tool",
                "copilot",
                "--target",
                str(repo),
                "--factory-repo",
                "acme/f",
                "--sha",
                SHA1,
            )
        self.assertEqual(list(outside.iterdir()), [])

    def test_deleted_file_is_reported_not_recreated_without_restore(self):
        self.install()
        (self.target / "CLAUDE.md").unlink()
        rc, lines = run("update", "--target", str(self.target))
        self.assertEqual(rc, 2)
        self.assertFalse((self.target / "CLAUDE.md").exists())
        self.assertTrue(any(line.startswith("missing") for line in lines))
        rc, _ = run("update", "--target", str(self.target), "--restore")
        self.assertEqual(rc, 0)
        self.assertTrue((self.target / "CLAUDE.md").exists())

    def test_malformed_and_unsafe_lock_files(self):
        self.install()
        lock = self.target / ".factory/lock.json"
        lock.write_text("{not json")
        self.assertEqual(quiet_main(["verify", "--target", str(self.target)]), 1)
        data = {"factory_version": "x", "source_ref": "y", "params": {}, "files": {"../../etc/passwd": "0"}}
        lock.write_text(json.dumps(data))
        self.assertEqual(quiet_main(["verify", "--target", str(self.target)]), 1)

    def test_crlf_checkout_of_an_installed_file_still_verifies(self):
        self.install()
        path = self.target / "CLAUDE.md"
        self.assertEqual(run("verify", "--target", str(self.target))[0], 0)
        path.write_bytes(b"@AGENTS.md\r\n")
        self.assertEqual(run("verify", "--target", str(self.target))[0], 1)  # bytes differ: reported

    def test_hard_link_is_not_written_through(self):
        outside = self.target / "victim"
        outside.write_text("precious\n")
        repo = self.target / "repo"
        repo.mkdir()
        (repo / "AGENTS.md").write_text("mine\n")
        os.link(str(outside), str(repo / "AGENTS.md.factory-new"))
        run("install", "--tool", "codex", "--target", str(repo), "--no-ci")
        self.assertEqual(outside.read_text(), "precious\n")
        self.assertIn("codex", (repo / "AGENTS.md.factory-new").read_text())

    def test_no_half_install_when_a_later_destination_is_refused(self):
        repo = self.target / "repo"
        repo.mkdir()
        os.symlink(str(self.target / "x"), str(repo / "CLAUDE.md"))
        with self.assertRaises(factory.FactoryError):
            run("install", "--tool", "claude-code", "--target", str(repo), "--no-ci")
        self.assertFalse((repo / "AGENTS.md").exists())
        self.assertFalse((repo / ".factory").exists())

    def test_trailing_newline_in_parameters_is_rejected(self):
        for argv in (
            ["--sha", "a" * 40 + "\n", "--factory-repo", "acme/f"],
            ["--sha", SHA1, "--factory-repo", "acme/f\n"],
            ["--no-ci", "--with-codeowners", "x\n"],
        ):
            rc = quiet_main(["install", "--tool", "codex", "--target", str(self.target)] + argv)
            self.assertEqual(rc, 1, argv)

    def test_lock_without_tool_is_a_clean_error(self):
        self.install()
        lock = self.target / ".factory/lock.json"
        data = json.loads(lock.read_text())
        del data["params"]["tool"]
        lock.write_text(json.dumps(data))
        self.assertEqual(quiet_main(["update", "--target", str(self.target)]), 1)

    def test_python_profile_config_commands_and_ci(self):
        rc, _ = self.install("--profile", "python")
        self.assertEqual(rc, 0)
        self.assertIn('target-version = "py311"', (self.target / "ruff.toml").read_text())
        makefile = (self.target / "Makefile").read_text()
        self.assertIn("\truff check .", makefile)
        self.assertIn("make check", (self.target / "AGENTS.md").read_text())
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertIn("actions/lint-python@" + SHA1, workflow)
        self.assertIn("scope: changed", workflow)
        self.assertIn('protect: "ruff.toml Makefile"', workflow)
        self.assertNotIn("{{", workflow)
        self.assertFalse((self.target / "pyproject.toml").exists())  # no scaffold without --scaffold

    def test_python_scaffold_creates_a_working_layout(self):
        import subprocess

        rc, _ = self.install("--profile", "python", "--scaffold", "mypkg", "--python-target", "py312")
        self.assertEqual(rc, 0)
        self.assertIn('requires-python = ">=3.12"', (self.target / "pyproject.toml").read_text())
        self.assertTrue((self.target / "src/mypkg/__init__.py").exists())
        self.assertTrue((self.target / ".gitignore").exists())
        self.assertIn("scope: all", (self.target / ".github/workflows/guardrails.yml").read_text())
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=str(self.target),
            env=dict(os.environ, PYTHONPATH="src"),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_profile_arguments_are_validated(self):
        base = ["install", "--tool", "codex", "--target", str(self.target), "--no-ci"]
        self.assertEqual(quiet_main(base + ["--scaffold", "mypkg"]), 1)  # no profile
        self.assertEqual(quiet_main(base + ["--profile", "python", "--scaffold", "My-Pkg"]), 1)
        self.assertEqual(quiet_main(base + ["--profile", "python", "--python-target", "3.11"]), 1)
        self.assertFalse((self.target / ".factory").exists())

    def test_update_keeps_the_profile(self):
        self.install("--profile", "python")
        rc, _ = run("update", "--target", str(self.target), "--sha", SHA2)
        self.assertEqual(rc, 0)
        self.assertIn("lint-python@" + SHA2, (self.target / ".github/workflows/guardrails.yml").read_text())

    def test_factory_repo_cannot_traverse(self):
        rc = quiet_main(
            [
                "install",
                "--tool",
                "codex",
                "--target",
                str(self.target),
                "--factory-repo",
                "../..",
                "--sha",
                SHA1,
            ]
        )
        self.assertEqual(rc, 1)


class SharedPolicyTests(unittest.TestCase):
    """The shared rules of scripts/policy.json (ADR 0012): read by the trailer check, shipped with it."""

    def test_every_shipped_script_is_in_the_package(self):
        pyproject = (factory.ROOT / "pyproject.toml").read_text()
        for name in (
            *factory.ALL_SCRIPTS,
            factory.TEST_SCRIPT,
            "doctor.py",
            "local_check.py",
            "sync_report.py",
        ):
            self.assertIn('"scripts/%s" = "soc_factory/data/scripts/%s"' % (name, name), pyproject)

    def test_vendored_and_starter_installs_carry_the_policy(self):
        for level in ("standard", "starter"):
            with tempfile.TemporaryDirectory() as tmp:
                run("install", "--harness", "codex", "--target", tmp, "--vendor", "--level", level)
                copied = Path(tmp) / ".github/scripts"
                self.assertTrue((copied / "policy.json").is_file(), level)
                proc = real_run(
                    [sys.executable, "-I", str(copied / "check_trailers.py"), "--help"], capture_output=True
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_update_brings_the_policy_to_an_older_install(self):
        """A repository installed before policy.json existed gets it from `update`, without a conflict."""
        for level in ("standard", "starter"):
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                extra = ("--codeowner", "@alice") if level == "standard" else ()
                run("install", "--harness", "codex", "--target", tmp, "--vendor", "--level", level, *extra)
                policy = target / ".github/scripts/policy.json"
                policy.unlink()  # as installed by the previous version
                lock_path = target / ".factory/lock.json"
                check = target / ".github/scripts/check_trailers.py"
                previous = "# the trailer check as the previous version shipped it, its rules inline\n"
                check.write_text(previous)
                lock = json.loads(lock_path.read_text())
                del lock["files"][".github/scripts/policy.json"]
                lock["files"][".github/scripts/check_trailers.py"] = factory.digest(previous)
                lock_path.write_text(json.dumps(lock))
                rc, lines = run("update", "--target", tmp)
                self.assertEqual(rc, 0, lines)
                self.assertTrue(policy.is_file(), level)
                shipped = (factory.ROOT / "scripts/check_trailers.py").read_text()
                self.assertEqual(check.read_text(), shipped, level)  # replaced, as it was not edited
                self.assertFalse(list(target.rglob("*.factory-new")), level)
                self.assertEqual(run("verify", "--target", tmp)[0], 0, level)
                rc, lines = run("doctor", "--target", tmp, "--offline")
                self.assertEqual(rc, 0, (level, lines))

    def test_update_replaces_an_older_policy_without_the_shared_paths(self):
        """An unedited older copy is replaced; the repository file loses its old C3 entry."""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            run("install", "--harness", "codex", "--target", tmp, "--vendor", "--codeowner", "@alice")
            lock_path = target / ".factory/lock.json"
            lock = json.loads(lock_path.read_text())
            shared = target / ".github/scripts/policy.json"
            older = {k: v for k, v in json.loads(shared.read_text()).items() if k != "minimum_class"}
            repo = target / ".factory/policy.json"
            older_repo = {"policy_version": 1, "minimum_class": [{"class": "C3", "paths": ["/.github/"]}]}
            for path, content in ((shared, older), (repo, older_repo)):
                text = json.dumps(content, indent=2) + "\n"
                path.write_text(text)
                lock["files"][path.relative_to(target).as_posix()] = factory.digest(text)
            lock_path.write_text(json.dumps(lock))
            rc, lines = run("update", "--target", tmp)
            self.assertEqual(rc, 0, lines)
            self.assertIn("minimum_class", json.loads(shared.read_text()))
            self.assertEqual(json.loads(repo.read_text())["minimum_class"], [])
            self.assertFalse(list(target.rglob("*.factory-new")))
            self.assertEqual(run("doctor", "--target", tmp, "--offline")[0], 0)

    def test_check_fails_closed_without_a_usable_policy(self):
        script = factory.ROOT / "scripts/check_trailers.py"
        good = json.loads((factory.ROOT / "scripts/policy.json").read_text())
        cases = {
            "missing": None,
            "broken": "{",
            "version": '{"policy_version": 99}',
            "levels": '{"policy_version": 1}',
            "no floor": json.dumps({k: v for k, v in good.items() if k != "minimum_class"}),
            "floor": json.dumps(dict(good, minimum_class=[{"class": "C3", "paths": []}])),
        }
        for name, content in cases.items():
            with tempfile.TemporaryDirectory() as tmp:
                shutil.copy(script, tmp)
                if content is not None:
                    Path(tmp, "policy.json").write_text(content)
                proc = real_run(
                    [sys.executable, "-I", str(Path(tmp, "check_trailers.py")), "--range", "HEAD"],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(proc.returncode, 0, name)
                self.assertIn("policy", proc.stderr, name)

    def test_policy_validation(self):
        good = json.loads((factory.ROOT / "scripts/policy.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "policy.json")

            def load(policy):
                path.write_text(json.dumps(policy))
                return tr.load_policy(str(path))

            self.assertEqual(load(good)["D3"], {"C1", "C2"})
            self.assertEqual(tr.rule_6_text(load(good)), "D3 is C1-C2 only, D4 is C1 only")
            bad = {
                "version true": dict(good, policy_version=True),
                "version 1.0": dict(good, policy_version=1.0),
                "class C4": dict(good, classes=["C1", "C2", "C4"]),
                "level D5": dict(good, levels=dict(good["levels"], D5=["C1"])),
                "level missing": dict(good, levels={k: v for k, v in good["levels"].items() if k != "D0"}),
                "unknown class in a level": dict(good, levels=dict(good["levels"], D4=["C9"])),
                "not a string": dict(good, levels=dict(good["levels"], D0=[["C1"]])),
                "empty level": dict(good, levels=dict(good["levels"], D4=[])),
            }
            for name, policy in bad.items():
                with self.assertRaises(SystemExit, msg=name) as caught:
                    load(policy)
                self.assertIn("policy", str(caught.exception), name)

    def test_agent_contract_states_the_shared_rules(self):
        policy = json.loads((factory.ROOT / "scripts/policy.json").read_text())
        contract = (factory.ROOT / "docs/agent-contract.md").read_text()
        for klass in policy["classes"]:
            self.assertRegex(contract, r"\n\| %s \(" % klass)  # one row of the class table each
        every = set(policy["classes"])
        for level, allowed in policy["levels"].items():
            if set(allowed) == every:
                continue
            words = " and ".join(sorted(allowed)) + " only"
            self.assertRegex(contract, r"%s\s+\([a-z ]+, %s\)" % (level, words), level)


if __name__ == "__main__":
    unittest.main()


class VendorAndLevelTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def install(self, *extra):
        return run("install", "--harness", "codex", "--target", str(self.target), *extra)

    def steps(self):
        text = (self.target / ".github/workflows/guardrails.yml").read_text()
        return [
            line.split("uses:")[1].strip() for line in text.split("\n") if line.strip().startswith("- uses:")
        ]

    def test_vendor_needs_no_pin_and_copies_actions_with_their_scripts(self):
        with (
            mock.patch.object(factory, "default_factory_repo", return_value=None),
            mock.patch.object(factory, "source_ref", return_value="unknown"),
        ):
            rc, _ = self.install("--vendor", "--profile", "python")
        self.assertEqual(rc, 0)
        self.assertEqual(
            [s for s in self.steps() if "factory" in s],
            [
                "./.github/factory/actions/secrets",
                "./.github/factory/actions/unicode",
                "./.github/factory/actions/trailers",
                "./.github/factory/actions/protected-tests",
                "./.github/factory/actions/lint-python",
            ],
        )
        workflow = (self.target / ".github/workflows/guardrails.yml").read_text()
        self.assertNotIn("OWNER", workflow)
        self.assertNotIn("<SHA>", workflow)
        # a copied action finds its script at ../../../scripts/<name> from its own folder
        for action in sorted((self.target / ".github/factory/actions").iterdir()):
            for name in ("check_unicode.py", "check_trailers.py", "check_protected_tests.py"):
                if name in (action / "action.yml").read_text():
                    resolved = os.path.normpath(str(action / "../../../scripts" / name))
                    self.assertTrue(os.path.isfile(resolved), resolved)

    def test_vendor_survives_update_and_verify(self):
        self.install("--vendor")
        self.assertEqual(run("verify", "--target", str(self.target))[0], 0)
        self.assertEqual(run("update", "--target", str(self.target))[0], 0)
        lock = json.loads((self.target / ".factory/lock.json").read_text())
        self.assertTrue(lock["params"]["vendor"])

    def test_vendor_conflicts(self):
        self.assertEqual(
            quiet_main(
                ["install", "--harness", "codex", "--target", str(self.target), "--vendor", "--no-ci"]
            ),
            1,
        )

    def test_starter_level_runs_three_checks_only(self):
        rc, _ = self.install("--vendor", "--level", "starter")
        self.assertEqual(rc, 0)
        self.assertEqual(
            [s for s in self.steps() if "factory" in s],
            [
                "./.github/factory/actions/secrets",
                "./.github/factory/actions/unicode",
                "./.github/factory/actions/trailers",
            ],
        )
        self.assertFalse((self.target / ".github/scripts/check_protected_tests.py").exists())
        self.assertFalse((self.target / ".github/factory/actions/protected-tests").exists())

    def test_starter_level_refuses_a_profile(self):
        rc = quiet_main(
            [
                "install",
                "--harness",
                "codex",
                "--target",
                str(self.target),
                "--vendor",
                "--level",
                "starter",
                "--profile",
                "python",
            ]
        )
        self.assertEqual(rc, 1)


class FakeGitHub:
    """Stands in for `gh api`: one repository holding at most one ruleset."""

    def __init__(self, stored=None, drop=()):
        self.ruleset = None if stored is None else dict(stored, id=7)
        self.drop = drop  # parameters the "server" silently ignores when written
        self.writes = []
        self.default_branch = "main"
        self.branch_reads = []

    def __call__(self, args, body=None):
        args = list(args)
        if args[0] == "-X":
            method, path = args[1], args[2]
            self.writes.append((method, path))
            stored = json.loads(json.dumps(body))
            for rule in stored["rules"]:
                for key in self.drop:
                    (rule.get("parameters") or {}).pop(key, None)
            self.ruleset = dict(stored, id=7)
            return self.ruleset
        if args[0].split("?")[0].endswith("/rulesets"):
            if self.ruleset is None:
                return []
            summary = {"id": 7, "name": self.ruleset["name"]}
            summary.update({k: self.ruleset[k] for k in ("enforcement", "target") if k in self.ruleset})
            return [summary]
        path = args[0].split("?")[0]
        if "/rules/branches/" in path:  # what GitHub resolves for the default branch: active rules only
            self.branch_reads.append(path)
            if self.ruleset is None or self.ruleset.get("enforcement") != "active":
                return []
            return [dict(rule, ruleset_id=7) for rule in self.ruleset["rules"]]
        if path.count("/") == 2:  # repos/OWNER/NAME
            return {"default_branch": self.default_branch}
        return self.ruleset


class GithubSetupTests(unittest.TestCase):
    def setUp(self):
        self.wanted = json.loads((factory.ROOT / factory.RULESET_PATH).read_text())
        self.orig = factory.gh_api
        self.addCleanup(setattr, factory, "gh_api", self.orig)

    def setup(self, fake, *extra):
        factory.gh_api = fake
        lines = []
        args = factory.build_parser().parse_args(["github-setup", "--repo", "acme/code", *extra])
        return factory.cmd_github_setup(args, lines.append), lines

    def test_check_without_ruleset_writes_nothing(self):
        fake = FakeGitHub()
        rc, lines = self.setup(fake)
        self.assertEqual(rc, 1)
        self.assertEqual(fake.writes, [])
        self.assertTrue(any(line.startswith("missing") for line in lines))

    def test_apply_creates_then_reads_back(self):
        fake = FakeGitHub()
        rc, lines = self.setup(fake, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(fake.writes, [("POST", "repos/acme/code/rulesets")])
        self.assertTrue(lines[-1].startswith("applied"))

    def test_matching_ruleset_is_left_alone_and_extra_settings_are_fine(self):
        stored = json.loads(json.dumps(self.wanted))
        stored["rules"][2]["parameters"]["require_extra_approval_for_unattributed_changes"] = True
        stored["rules"][3]["parameters"]["required_status_checks"][0]["integration_id"] = 15368
        fake = FakeGitHub(stored)
        rc, _ = self.setup(fake, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(fake.writes, [])

    def test_a_ruleset_on_a_later_page_is_found(self):
        stored = FakeGitHub(self.wanted)

        def paged(args, body=None):
            if args[0].endswith("&page=1"):
                return [{"id": i, "name": "other"} for i in range(100)]
            return stored(args, body)

        rc, lines = self.setup(paged, "--apply")
        self.assertEqual(rc, 0, lines)
        self.assertEqual(stored.writes, [])

    def test_code_owner_review_switched_off_is_reported_and_fixed(self):
        stored = json.loads(json.dumps(self.wanted))
        stored["rules"][2]["parameters"]["require_code_owner_review"] = False
        fake = FakeGitHub(stored)
        rc, lines = self.setup(fake)
        self.assertEqual(rc, 1)
        self.assertTrue(any("require_code_owner_review" in line for line in lines))
        self.assertEqual(fake.writes, [])
        rc, _ = self.setup(fake, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(fake.writes, [("PUT", "repos/acme/code/rulesets/7")])

    def test_a_bypass_actor_is_drift(self):
        stored = json.loads(json.dumps(self.wanted))
        stored["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        rc, lines = self.setup(FakeGitHub(stored))
        self.assertEqual(rc, 1)
        self.assertTrue(any(line.startswith("differs  bypass_actors") for line in lines))

    def test_apply_fails_when_github_drops_a_setting(self):
        fake = FakeGitHub(drop=("require_code_owner_review",))
        rc, lines = self.setup(fake, "--apply")
        self.assertEqual(rc, 1)
        self.assertTrue(any("require_code_owner_review" in line for line in lines))
        self.assertTrue(any("did not keep" in line for line in lines))

    def test_bad_repository_name_and_missing_gh(self):
        factory.gh_api = FakeGitHub()
        for repo in ("acme", "acme/code\n", "a b/c"):
            rc = quiet_main(["github-setup", "--repo", repo])
            self.assertEqual(rc, 1, repo)
        factory.gh_api = self.orig
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(quiet_main(["github-setup", "--repo", "acme/code"]), 1)


real_run = subprocess.run


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.orig = factory.gh_api
        self.addCleanup(setattr, factory, "gh_api", self.orig)

    def install(self, *extra):
        return run("install", "--harness", "codex", "--target", str(self.target), "--vendor", *extra)

    def doctor(self, *extra):
        return run("doctor", "--target", str(self.target), *extra)

    def test_not_installed(self):
        rc, lines = self.doctor()
        self.assertEqual(rc, 1)
        self.assertIn("FAIL", lines[0])

    def test_ready_with_owner_and_profile(self):
        self.install("--codeowner", "@alice", "--profile", "python")
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertTrue(lines[-1].startswith("files ready; the GitHub ruleset was not verified"), lines[-1])
        self.assertTrue(any("TODO" in line for line in lines))  # AGENTS.md still to complete
        self.assertTrue(any("ruleset not checked" in line for line in lines))

    def test_missing_codeowners_and_deleted_file_fail(self):
        self.install()
        rc, lines = self.doctor()
        self.assertEqual(rc, 1)
        self.assertTrue(any("no CODEOWNERS file" in line for line in lines))
        (self.target / "AGENTS.md").unlink()
        self.assertTrue(any("missing: AGENTS.md" in line for line in self.doctor()[1]))

    def test_catch_all_owner_is_not_enough(self):
        self.install("--codeowner", "@alice", "--profile", "python")
        (self.target / ".github/CODEOWNERS").write_text("* @alice\n")
        rc, lines = self.doctor()
        self.assertEqual(rc, 1)
        self.assertTrue(any("ruff.toml" in line and "no specific" in line for line in lines))

    def test_ruleset_check_through_the_api(self):
        self.install("--codeowner", "@alice")
        factory.gh_api = FakeGitHub()
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 1)
        self.assertTrue(any("no ruleset" in line for line in lines))
        factory.gh_api = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("matches" in line for line in lines))

    def test_scans_off_are_reported(self):
        self.install("--codeowner", "@alice")
        _, lines = self.doctor()
        self.assertTrue(any(line.startswith("WARN") and "no dependency scan" in line for line in lines))
        self.assertTrue(any(line.startswith("WARN") and "no code scan" in line for line in lines))
        workflow = self.target / factory.WORKFLOW_PATH
        text = factory.enable_step(factory.enable_step(workflow.read_text(), "deps"), "sast")
        workflow.write_text(text)
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertFalse(any("scan in the workflow" in line for line in lines))

    def test_second_reviewer_reported_from_the_rulesets(self):
        self.install("--codeowner", "@alice")
        shipped = json.loads((factory.ROOT / factory.RULESET_PATH).read_text())
        factory.gh_api = FakeGitHub(shipped)
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any(line.startswith("WARN") and "second reviewer" in line for line in lines))
        two = json.loads(json.dumps(shipped))
        pull = next(r for r in two["rules"] if r["type"] == "pull_request")
        pull["parameters"]["required_approving_review_count"] = 2
        factory.gh_api = FakeGitHub(two)
        _, lines = self.doctor("--repo", "acme/code")
        self.assertFalse(any("second reviewer" in line for line in lines), lines)

    def test_unreadable_ruleset_for_the_second_reviewer_is_a_warning(self):
        self.install("--codeowner", "@alice")
        fake = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))
        calls = []

        def flaky(args, body=None):
            calls.append(args)
            if len(calls) == 3:  # list, the factory ruleset, then the default branch
                raise factory.FactoryError("HTTP 403")
            return fake(args, body)

        factory.gh_api = flaky
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(
            any(
                line.startswith("WARN") and "could not read the rules of the default branch" in line
                for line in lines
            )
        )
        self.assertTrue(any("matches" in line for line in lines))

    def test_two_reviewer_rule(self):
        def pull(**params):
            return {"type": "pull_request", "parameters": params}

        rule = doctor.two_reviewer_rule
        team = {"reviewer": {"id": 1, "type": "Team"}, "file_patterns": ["src/**"], "minimum_approvals": 1}
        self.assertFalse(rule([]))
        self.assertFalse(rule([{"type": "deletion"}, pull(required_approving_review_count=1)]))
        self.assertTrue(rule([pull(required_approving_review_count=2)]))
        self.assertTrue(rule([pull(required_approving_review_count=1, required_reviewers=[team])]))
        self.assertFalse(rule([pull(required_reviewers=[team])]))  # a team alone is one reviewer
        visibility = dict(team, minimum_approvals=0)
        self.assertFalse(rule([pull(required_approving_review_count=1, required_reviewers=[visibility])]))
        # two rulesets add up, as on GitHub: one approval from one, the team from the other
        self.assertTrue(rule([pull(required_approving_review_count=1), pull(required_reviewers=[team])]))

    def test_branch_rules_are_read_page_by_page(self):
        pages = [{"default_branch": "main"}, [{"type": "deletion"}] * 100, [{"type": "pull_request"}]]
        with mock.patch.object(factory, "gh_api", side_effect=pages) as api:
            self.assertEqual(len(doctor.branch_rules(factory, "acme/code")), 101)
        self.assertIn("page=2", api.call_args[0][0][0])
        with mock.patch.object(
            factory, "gh_api", side_effect=[{"default_branch": "main"}, {"message": "odd"}]
        ):
            with self.assertRaises(factory.FactoryError):  # not a list: a clean error, not a crash
                doctor.branch_rules(factory, "acme/code")

    def test_failing_rules_call_after_the_default_branch_is_a_warning(self):
        self.install("--codeowner", "@alice")
        fake = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))

        def flaky(args, body=None):
            if "/rules/branches/" in args[0]:
                raise factory.FactoryError("HTTP 404")
            return fake(args, body)

        factory.gh_api = flaky
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any(line.startswith("WARN") and "could not read the rules" in line for line in lines))
        self.assertTrue(any("matches" in line for line in lines))

    def test_branch_rules_asks_github_for_the_default_branch(self):
        fake = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))
        fake.default_branch = "release/2.x"
        factory.gh_api = fake
        rules = doctor.branch_rules(factory, "acme/code")
        self.assertIn("pull_request", [r["type"] for r in rules])
        self.assertEqual(fake.branch_reads, ["repos/acme/code/rules/branches/release%2F2.x"])
        fake.ruleset["enforcement"] = "evaluate"  # not in force: GitHub leaves it out
        self.assertEqual(doctor.branch_rules(factory, "acme/code"), [])
        fake.default_branch = None
        with self.assertRaises(factory.FactoryError):
            doctor.branch_rules(factory, "acme/code")

    def test_scans_on_reads_only_uncommented_steps(self):
        text = (
            "steps:\n"
            "  # - uses: OWNER/soc-software-factory/.github/actions/deps@abc\n"
            "  - uses: ./.github/factory/actions/sast   # vendored\n"
            "  - uses: OWNER/other/.github/actions/sastish@abc\n"
        )
        self.assertEqual(doctor.scans_on(factory, text), {"sast"})
        pinned = "      - uses: OWNER/soc-software-factory/.github/actions/deps@0123abcd\n"
        self.assertEqual(doctor.scans_on(factory, pinned), {"deps"})

    def git_origin(self, url):
        real_run(["git", "init", "-q", str(self.target)], check=True)
        real_run(["git", "-C", str(self.target), "remote", "add", "origin", url], check=True)

    def test_repository_from_origin_without_repo(self):
        self.install("--codeowner", "@alice")
        self.git_origin("git@github.com:acme/code.git")
        factory.gh_api = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertIn("repository: acme/code (from origin; --offline to skip GitHub)", lines)
        self.assertTrue(any("matches" in line for line in lines))
        self.assertTrue(any("second reviewer" in line for line in lines))
        self.assertEqual(lines[-1], "ready")

    def test_offline_and_other_hosts_do_not_call_github(self):
        self.install("--codeowner", "@alice")

        def no_call(*a, **k):
            raise AssertionError("GitHub was called")

        factory.gh_api = no_call
        self.git_origin("https://github.com/acme/code.git")
        rc, lines = self.doctor("--offline")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("not checked (--offline)" in line for line in lines))
        real_run(
            ["git", "-C", str(self.target), "remote", "set-url", "origin", "https://gitlab.com/acme/code"]
        )
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("not checked, nor whether C3" in line for line in lines))
        with self.assertRaises(SystemExit):  # argparse: the two cannot go together
            quiet_main(["doctor", "--repo", "acme/code", "--offline"])

    def test_origin_check_failure_points_to_offline(self):
        self.install("--codeowner", "@alice")
        self.git_origin("https://github.com/acme/code")

        def boom(*a, **k):
            raise factory.FactoryError("gh: not logged in")

        factory.gh_api = boom
        rc, lines = self.doctor()
        self.assertEqual(rc, 1)
        self.assertTrue(any("Or run with --offline" in line for line in lines))

    def test_origin_lookup_is_pinned_to_github_com(self):
        self.install("--codeowner", "@alice")
        self.git_origin("https://tok3n@github.com/acme/code.git")
        fake = FakeGitHub(json.loads((factory.ROOT / factory.RULESET_PATH).read_text()))
        hosts = []

        def spy(args, body=None):
            hosts.append(os.environ.get("GH_HOST"))
            return fake(args, body)

        factory.gh_api = spy
        with mock.patch.dict(os.environ, {"GH_HOST": "ghe.example.com"}):
            rc, lines = self.doctor()
            self.assertEqual(os.environ["GH_HOST"], "ghe.example.com")  # put back afterwards
            self.assertEqual(rc, 0, lines)
            self.assertEqual(set(hosts), {"github.com"})
            self.assertFalse(any("tok3n" in line for line in lines))  # the address is never printed
            hosts.clear()
            rc, lines = self.doctor("--repo", "other/name")  # explicit: gh's own host, no origin line
            self.assertEqual(set(hosts), {"ghe.example.com"})
            self.assertFalse(any("from origin" in line for line in lines))

    def test_no_github_origin_is_not_checked(self):
        self.install("--codeowner", "@alice")

        def no_call(*a, **k):
            raise AssertionError("GitHub was called")

        factory.gh_api = no_call
        real_run(["git", "init", "-q", str(self.target)], check=True)  # no origin at all
        for url in (None, "git@github-work:acme/code.git", "https://ghe.example.com/acme/code"):
            if url:
                real_run(["git", "-C", str(self.target), "remote", "remove", "origin"], capture_output=True)
                real_run(["git", "-C", str(self.target), "remote", "add", "origin", url], check=True)
            rc, lines = self.doctor()
            self.assertEqual(rc, 0, (url, lines))
            self.assertTrue(any("not checked, nor whether C3" in line for line in lines), url)

    def test_target_inside_another_repository_does_not_use_its_origin(self):
        outer = Path(self._tmp.name) / "outer"
        outer.mkdir()
        real_run(["git", "init", "-q", str(outer)], check=True)
        real_run(
            ["git", "-C", str(outer), "remote", "add", "origin", "https://github.com/acme/outer"], check=True
        )
        self.target = outer / "sub"
        self.target.mkdir()
        self.install("--codeowner", "@alice")

        def no_call(*a, **k):
            raise AssertionError("GitHub was called")

        factory.gh_api = no_call
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("not checked, nor whether C3" in line for line in lines))

    def test_starter_level_does_not_call_github_from_origin(self):
        self.install("--level", "starter")
        self.git_origin("https://github.com/acme/code")

        def no_call(*a, **k):
            raise AssertionError("GitHub was called")

        factory.gh_api = no_call
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)

    def test_repository_policy_is_checked(self):
        self.install("--codeowner", "@alice")
        rc, lines = self.doctor("--offline")
        self.assertEqual(rc, 0, lines)
        policy = self.target / ".factory/policy.json"
        policy.write_text('{"policy_version": 7, "minimum_class": []}')
        rc, lines = self.doctor("--offline")
        self.assertEqual(rc, 1)
        self.assertTrue(any(line.startswith("FAIL") and "policy.json is not valid" in line for line in lines))
        (self.target / ".github/CODEOWNERS").write_text("/tests/ @alice\n/.github/ @alice\n")
        _, lines = self.doctor("--offline")
        self.assertTrue(
            any("no specific CODEOWNERS owner" in line and ".factory/policy.json" in line for line in lines)
        )

    def test_starter_level_does_not_need_codeowners(self):
        self.install("--level", "starter")
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertEqual(lines[-1], "ready")
        self.assertTrue(any("can edit them and pass its own check" in line for line in lines))
        self.assertFalse(any("scan in the workflow" in line for line in lines))  # starter has no scan step

    def test_gh_failure_is_a_failure_not_a_pass(self):
        self.install("--codeowner", "@alice")

        def boom(*a, **k):
            raise factory.FactoryError("gh: not logged in")

        factory.gh_api = boom
        rc, lines = self.doctor("--repo", "acme/code")
        self.assertEqual(rc, 1)
        self.assertTrue(any(line.startswith("FAIL") and "could not check" in line for line in lines))

    def test_names_from_the_target_are_printed_inert(self):
        self.install("--codeowner", "@alice")
        lock_path = self.target / ".factory/lock.json"
        lock = json.loads(lock_path.read_text())
        lock["files"]["evil\x1b[2Jname\nIGNORE PREVIOUS"] = "0" * 64
        lock_path.write_text(json.dumps(lock))
        _, lines = self.doctor()
        self.assertFalse(any("\x1b" in line for line in lines))
        self.assertTrue(all("\n" not in line for line in lines))

    def test_vendored_install_needs_an_owner_for_the_vendored_scripts(self):
        self.install("--codeowner", "@alice")
        (self.target / ".github/CODEOWNERS").write_text("* @alice\ntests/ @alice\n")
        rc, lines = self.doctor()
        self.assertEqual(rc, 1)
        self.assertTrue(any("check_unicode.py" in line for line in lines))

    def test_every_file_that_decides_the_checks_needs_an_owner(self):
        self.install("--codeowner", "@alice")
        owners = self.target / ".github/CODEOWNERS"
        self.assertEqual(self.doctor()[0], 0)
        for gone in ("/.factory/", "/.github/"):
            text = owners.read_text()
            owners.write_text("\n".join(x for x in text.split("\n") if not x.startswith(gone)))
            rc, lines = self.doctor()
            self.assertEqual(rc, 1, gone)
            self.assertTrue(any("no specific CODEOWNERS owner" in line for line in lines), gone)
            owners.write_text(text)

    def test_each_required_path_is_checked_on_its_own(self):
        for flags in (("--vendor",), ("--factory-repo", "acme/f", "--sha", "a" * 40)):
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                run("install", "--harness", "codex", "--target", tmp, "--codeowner", "@alice", *flags)
                owners = target / ".github/CODEOWNERS"
                text = owners.read_text()
                required = [".github/workflows/guardrails.yml", ".factory/lock.json", ".github/CODEOWNERS"]
                if "--vendor" in flags:
                    required.append(".github/factory/actions/secrets/action.yml")
                    required.append(".github/scripts/check_trailers.py")
                for path in required:
                    # a later catch-all for this one path removes its specific owner
                    owners.write_text(text + "\n/%s\n" % path)
                    rc, lines = run("doctor", "--target", tmp)
                    self.assertEqual(rc, 1, (flags[0], path))
                    self.assertTrue(any(path in line for line in lines), (flags[0], path))
                    owners.write_text(text)
                self.assertEqual(run("doctor", "--target", tmp)[0], 0)

    def test_starter_workflow_has_least_privilege(self):
        self.install("--level", "starter")
        text = (self.target / ".github/workflows/guardrails.yml").read_text()
        for needle in ("security-events", "actions: read", "pull-requests", "deps", "sast", "CodeQL"):
            self.assertNotIn(needle, text, needle)
        self.assertIn("contents: read", text)
        self.assertEqual(text.count("- uses: ./"), 3)


class InitTests(unittest.TestCase):
    ENV = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, self.ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, *args):
        return factory.git(self.target, *args)

    def init(self, *extra):
        if {"--commit", "--push"} & set(extra) and "--assisted" not in extra:
            extra = (*extra, "--assisted", "none")
        return run("init", "--harness", "codex", "--target", str(self.target), "--vendor", *extra)

    def test_without_commit_it_installs_and_prints_the_next_steps(self):
        rc, lines = self.init()
        self.assertEqual(rc, 0)
        self.assertTrue(any("github-setup" in line for line in lines))
        self.assertFalse((self.target / ".git").exists())

    def test_commit_in_an_empty_repository_creates_main_first(self):
        self.git("init", "-q")
        rc, lines = self.init("--commit")
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "chore/install-factory")
        self.assertEqual(self.git("log", "--format=%s", "main"), "chore: initial commit")
        self.assertEqual(self.git("rev-list", "--count", "main..HEAD"), "1")
        message = self.git("log", "-1", "--format=%B")
        self.assertIn("Factory-Assisted: none\nChange-Class: C3", message)
        self.assertEqual(self.git("status", "--porcelain"), "")  # everything installed is committed
        check = real_run(  # the factory's own check accepts what init committed
            [
                sys.executable,
                "-I",
                str(factory.ROOT / "scripts/check_trailers.py"),
                "--range",
                "main..HEAD",
                "--require",
            ],
            cwd=self.target,
            capture_output=True,
            text=True,
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn(".factory/lock.json", self.git("ls-files"))

    def test_commit_branches_from_the_current_branch(self):
        self.git("init", "-q", "-b", "trunk")
        (self.target / "README.md").write_text("hi\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "first")
        rc, lines = self.init("--commit", "--branch", "chore/factory")
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("base trunk" in line for line in lines))
        self.assertEqual(self.git("rev-list", "--count", "trunk..HEAD"), "1")

    def test_next_steps_without_commit_are_commands_that_work(self):
        self.git("init", "-q", "-b", "main")
        rc, lines = self.init()
        self.assertEqual(rc, 0)
        text = "\n".join(lines)
        self.assertNotIn("re-run with --commit", text)
        for needle in ("checkout -b chore/install-factory", "Factory-Assisted: TOOL/Dn", "push -u origin"):
            self.assertIn(needle, text)

    def follow(self, lines, remote):
        """Run the printed git commands, with the remote URL replaced by a local bare repository."""
        pushed = []
        for line in lines:
            if not line.startswith("     git -C"):
                continue
            command = shlex.split(line)
            if command[3:6] == ["remote", "add", "origin"]:
                command[6] = remote
            if command[3] == "push":
                pushed.append(command[-1])
            subprocess.run(command, check=True, capture_output=True)
        return pushed

    def test_printed_steps_publish_main_before_the_install_branch(self):
        for extra in (("--commit",), ()):
            with tempfile.TemporaryDirectory() as tmp:
                remote, target = Path(tmp) / "o.git", Path(tmp) / "a"
                target.mkdir()
                factory.git(Path(tmp), "init", "-q", "--bare", str(remote))
                factory.git(target, "init", "-q")
                flags = (*extra, "--assisted", "none")
                rc, lines = run("init", "--harness", "codex", "--target", str(target), "--vendor", *flags)
                self.assertEqual(rc, 0)
                self.assertEqual(self.follow(lines, str(remote)), ["main", "chore/install-factory"], extra)
                self.assertEqual(factory.git(remote, "log", "--format=%s", "main"), "chore: initial commit")
                gh = next(line for line in lines if "gh pr create" in line)
                self.assertIn("--base main", gh)

    def test_local_history_and_empty_remote_push_main_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote = Path(tmp) / "o.git"
            factory.git(Path(tmp), "init", "-q", "--bare", str(remote))
            self.git("init", "-q", "-b", "main")
            (self.target / "README.md").write_text("hi\n")
            self.git("add", "README.md")
            self.git("commit", "-q", "-m", "first")
            rc, lines = self.init("--commit")
            self.assertTrue(any("only if the GitHub repository is still empty" in line for line in lines))
            self.git("checkout", "-q", "main")
            self.git("branch", "-q", "-D", "chore/install-factory")
            for name in (".factory", ".github", ".agents"):
                shutil.rmtree(self.target / name, ignore_errors=True)
            self.git("clean", "-qfd")
            self.git("remote", "add", "origin", str(remote))
            fake_gh = mock.Mock(returncode=0, stdout="url", stderr="")
            with mock.patch.object(
                factory.subprocess,
                "run",
                side_effect=lambda cmd, **kw: fake_gh if cmd[0] == "gh" else real_run(cmd, **kw),
            ):
                rc, lines = self.init("--push")
            self.assertEqual(rc, 0, lines)
            heads = factory.git(remote, "for-each-ref", "--format=%(refname:short)", "refs/heads")
            self.assertEqual(sorted(heads.split()), ["chore/install-factory", "main"])

    def test_an_origin_that_is_not_on_github_com_is_not_added_twice(self):
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github-work:o/r.git")
        _, lines = self.init()
        self.assertFalse(any("remote add origin" in line for line in lines))

    def test_dry_run_and_non_git_target(self):
        rc, _ = self.init("--dry-run", "--commit")
        self.assertEqual(rc, 0)
        self.assertFalse((self.target / ".factory").exists())
        with self.assertRaises(factory.FactoryError):
            self.init("--commit")
        self.assertFalse((self.target / ".factory").exists())  # nothing written before the refusal

    def test_push_without_a_remote_fails_cleanly(self):
        self.git("init", "-q")
        with self.assertRaises(factory.FactoryError) as caught:
            self.init("--push")
        self.assertIn("origin", str(caught.exception))
        self.assertFalse((self.target / ".factory").exists())

    def test_staged_unrelated_files_are_refused_and_never_committed(self):
        self.git("init", "-q", "-b", "main")
        (self.target / "README.md").write_text("hi\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "first")
        (self.target / "unrelated.txt").write_text("x\n")
        self.git("add", "unrelated.txt")
        with self.assertRaises(factory.FactoryError) as caught:
            self.init("--commit")
        self.assertIn("staged", str(caught.exception))
        self.assertFalse((self.target / ".factory").exists())
        # staged files in an empty repository are refused too (they would land in the initial commit)
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        factory.git(Path(other.name), "init", "-q")
        (Path(other.name) / "secret.txt").write_text("x\n")
        factory.git(Path(other.name), "add", "secret.txt")
        with self.assertRaises(factory.FactoryError):
            flags = ("--vendor", "--commit", "--assisted", "none")
            run("init", "--harness", "codex", "--target", other.name, *flags)

    def test_invalid_or_taken_branch_is_refused_before_anything_is_written(self):
        self.git("init", "-q", "-b", "main")
        (self.target / "README.md").write_text("hi\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "first")
        self.git("branch", "taken")
        for name in ("bad name", "--orphan", "taken", "a..b"):
            with self.assertRaises(factory.FactoryError, msg=name):
                self.init("--commit", "--branch=" + name)
            self.assertFalse((self.target / ".factory").exists(), name)
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")

    def test_assisted_trailers(self):
        self.git("init", "-q", "-b", "main")
        (self.target / "README.md").write_text("hi\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "first")
        rc, lines = self.init("--commit", "--assisted", "codex/D2")
        self.assertEqual(rc, 0, lines)
        message = self.git("log", "-1", "--format=%B")
        self.assertIn("Factory-Assisted: codex/D2", message)
        self.assertIn("Change-Class: C3", message)
        parsed = self.git("log", "-1", "--format=%(trailers:only,unfold)")  # what git itself sees
        self.assertEqual(parsed.split("\n"), ["Factory-Assisted: codex/D2", "Change-Class: C3"])
        for bad in ("codex/D3", "x y", "codex"):
            with self.assertRaises(factory.FactoryError, msg=bad):
                run("init", "--harness", "codex", "--target", self.target.as_posix(), "--assisted", bad)

    def test_gh_failure_is_an_error_after_the_push(self):
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        factory.git(Path(remote.name), "init", "-q", "--bare")
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", remote.name)
        failed = mock.Mock(returncode=1, stdout="", stderr="not logged in")
        with mock.patch.object(
            factory.subprocess,
            "run",
            side_effect=lambda cmd, **kw: failed if cmd[0] == "gh" else real_run(cmd, **kw),
        ):
            with self.assertRaises(factory.FactoryError) as caught:
                self.init("--push")
        self.assertIn("gh pr create failed", str(caught.exception))
        heads = factory.git(Path(remote.name), "for-each-ref", "--format=%(refname:short)", "refs/heads")
        self.assertEqual(
            sorted(heads.split()), ["chore/install-factory", "main"]
        )  # empty repo: main pushed too


class DriftTests(unittest.TestCase):
    """doctor fails on what would leave a repository unprotected while looking installed."""

    WORKFLOW = ".github/workflows/guardrails.yml"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.target = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def install(self, *extra):
        return run("install", "--harness", "codex", "--target", str(self.target), "--vendor", *extra)

    def doctor(self):
        return run("doctor", "--target", str(self.target))

    def failed(self, needle):
        rc, lines = self.doctor()
        self.assertEqual(rc, 1, lines)
        self.assertTrue(any(x.startswith("FAIL") and needle in x for x in lines), lines)

    def edit(self, rel, old, new):
        path = self.target / rel
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def test_an_edited_check_fails_even_when_the_lock_is_edited_too(self):
        self.install("--codeowner", "@alice")
        for rel in (self.WORKFLOW, ".github/scripts/check_unicode.py"):
            original = (self.target / rel).read_text()
            (self.target / rel).write_text(original + "      - run: exit 0\n")
            self.failed(rel)
            lock_path = self.target / ".factory/lock.json"
            lock = json.loads(lock_path.read_text())
            lock["files"][rel] = factory.file_digest(self.target / rel)
            lock_path.write_text(json.dumps(lock))
            self.failed(rel)
            del lock["files"][rel]
            lock_path.write_text(json.dumps(lock))
            self.failed(rel)
            (self.target / rel).write_text(original)
        self.assertEqual(self.doctor()[0], 0)

    def test_a_disabled_step_is_not_hidden_by_commenting_it_out(self):
        self.install("--codeowner", "@alice")
        self.edit(self.WORKFLOW, "      - uses: ./.github/factory/actions/secrets", "      # - uses: x")
        self.failed(self.WORKFLOW)

    def test_switching_on_the_optional_steps_is_accepted(self):
        self.install("--codeowner", "@alice")
        self.edit(
            self.WORKFLOW,
            "# - uses: ./.github/factory/actions/deps",
            "- uses: ./.github/factory/actions/deps",
        )
        self.edit(
            self.WORKFLOW,
            "# - uses: ./.github/factory/actions/sast",
            "- uses: ./.github/factory/actions/sast",
        )
        self.edit(self.WORKFLOW, "#   with:", "  with:")
        self.edit(self.WORKFLOW, "#     languages: python", "    languages: go, python")
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.edit(self.WORKFLOW, "languages: go, python", "languages: go\n        if: false")
        self.failed(self.WORKFLOW)

    def test_optional_trailers_are_a_warning(self):
        self.install("--codeowner", "@alice")
        self.edit(self.WORKFLOW, 'require: "true"', 'require: "false"')
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any(x.startswith("WARN") and "rule 8" in x for x in lines))

    def test_a_conflict_is_reported_until_merged_and_kept(self):
        (self.target / "AGENTS.md").write_text("our own rules\n")
        self.assertEqual(self.install("--codeowner", "@alice")[0], 2)
        self.failed("AGENTS.md.factory-new")
        self.failed("never installed by the factory: AGENTS.md")
        (self.target / "AGENTS.md.factory-new").unlink()
        rc, lines = run("update", "--target", str(self.target), "--keep", "AGENTS.md")
        self.assertEqual(rc, 0, lines)
        self.assertEqual((self.target / "AGENTS.md").read_text(), "our own rules\n")
        self.assertEqual(self.doctor()[0], 0)
        self.assertEqual(run("update", "--target", str(self.target))[0], 0)  # it stays kept
        with self.assertRaises(factory.FactoryError):
            run("update", "--target", str(self.target), "--keep", "README.md")

    def lock_params(self, **changes):
        path = self.target / ".factory/lock.json"
        lock = json.loads(path.read_text())
        lock["params"].update(changes)
        path.write_text(json.dumps(lock))

    def test_no_ci_in_the_lock_does_not_hide_the_workflow(self):
        self.install("--codeowner", "@alice")
        self.lock_params(no_ci=True, vendor=False)
        self.failed("says no CI")

    def test_a_pinned_install_names_what_it_calls(self):
        flags = ("--codeowner", "@alice", "--factory-repo", "acme/f", "--sha", SHA1)
        run("install", "--harness", "codex", "--target", str(self.target), *flags)
        rc, lines = self.doctor()
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any("acme/f@" + SHA1 in line for line in lines))
        self.edit(self.WORKFLOW, "acme/f/.github/actions/secrets", "evil/f/.github/actions/secrets")
        self.failed(self.WORKFLOW)

    def test_a_symlinked_workflows_folder_fails(self):
        self.install("--codeowner", "@alice")
        (self.target / ".github/workflows").rename(self.target / "moved")
        (self.target / ".github/workflows").symlink_to(self.target / "moved")
        self.failed(self.WORKFLOW)

    def test_a_step_hidden_behind_a_character_yaml_does_not_break_on(self):
        self.install("--codeowner", "@alice")
        self.edit(
            self.WORKFLOW,
            "      - uses: ./.github/factory/actions/secrets",
            "# x\x85      - uses: ./.github/factory/actions/secrets",
        )
        self.failed(self.WORKFLOW)

    def test_owners_are_required_even_for_checks_dropped_from_the_lock(self):
        self.install("--codeowner", "@alice")
        path = self.target / ".factory/lock.json"
        lock = json.loads(path.read_text())
        lock["files"] = {k: v for k, v in lock["files"].items() if not k.startswith(".github/scripts/")}
        path.write_text(json.dumps(lock))
        (self.target / ".github/CODEOWNERS").write_text("/.github/factory/ @a\n/.github/w* @a\ntests/ @a\n")
        self.failed("check_unicode.py")

    def test_an_older_command_says_to_upgrade(self):
        self.install("--codeowner", "@alice")
        path = self.target / ".factory/lock.json"
        lock = json.loads(path.read_text())
        lock["factory_version"] = "9.0.0"
        path.write_text(json.dumps(lock))
        self.failed("newer or unknown factory version")

    def test_keep_refuses_an_edited_check_and_accepts_an_enabled_step(self):
        self.install("--codeowner", "@alice")
        keep = ("update", "--target", str(self.target), "--keep", self.WORKFLOW)
        self.edit(
            self.WORKFLOW,
            "# - uses: ./.github/factory/actions/deps",
            "- uses: ./.github/factory/actions/deps",
        )
        self.assertEqual(run(*keep)[0], 0)
        self.assertEqual(run("verify", "--target", str(self.target))[0], 1)  # still differs from the factory
        self.edit(self.WORKFLOW, "fetch-depth: 0", "fetch-depth: 1")
        with self.assertRaises(factory.FactoryError):
            run(*keep)

    def test_verify_prints_names_inert(self):
        self.install()
        lock_path = self.target / ".factory/lock.json"
        lock = json.loads(lock_path.read_text())
        lock["files"]["evil\x1b[31m.txt"] = "0" * 64
        lock_path.write_text(json.dumps(lock))
        _, lines = run("verify", "--target", str(self.target))
        self.assertFalse(any("\x1b" in line for line in lines))

    def test_blocked_destinations_are_refused_before_anything_is_written(self):
        for make in (lambda t: (t / ".factory").write_text(""), lambda t: (t / "AGENTS.md").mkdir()):
            with tempfile.TemporaryDirectory() as tmp:
                make(Path(tmp))
                with self.assertRaises(factory.FactoryError):
                    run("install", "--harness", "codex", "--target", tmp, "--vendor")
                self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_commit_and_push_need_a_declaration(self):
        for flag in ("--commit", "--push"):
            with self.assertRaises(factory.FactoryError) as caught:
                run("init", "--harness", "codex", "--target", str(self.target), "--vendor", flag)
            self.assertIn("--assisted is required", str(caught.exception))
        self.assertEqual(list(self.target.iterdir()), [])

    def test_rulesets_are_read_page_by_page(self):
        pages = [[{"name": "r%d" % i} for i in range(100)], [{"name": "last"}]]
        with mock.patch.object(factory, "gh_api", side_effect=pages) as api:
            self.assertEqual(len(factory.list_rulesets("acme/code")), 101)
        self.assertIn("page=2", api.call_args[0][0][0])
        with mock.patch.object(factory, "gh_api", return_value={"message": "odd"}):
            with self.assertRaises(factory.FactoryError):
                factory.list_rulesets("acme/code")


class VendorLintTests(unittest.TestCase):
    def install(self, *extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rc, _ = run("install", "--harness", "codex", "--target", tmp.name, "--profile", "python", *extra)
        self.assertEqual(rc, 0)
        return Path(tmp.name)

    def test_vendored_scripts_are_excluded_from_lint_by_name(self):
        target = self.install("--vendor")
        config = (target / "ruff.toml").read_text()
        copied = sorted(p.name for p in (target / ".github/scripts").iterdir() if p.suffix == ".py")
        self.assertEqual(sorted(re.findall(r'"\.github/scripts/([a-z_]+\.py)"', config)), copied)
        self.assertNotIn('".github/scripts"', config)  # the team's own scripts stay linted

    def test_nothing_is_excluded_without_vendor(self):
        target = self.install("--factory-repo", "acme/f", "--sha", "a" * 40)
        config = (target / "ruff.toml").read_text()
        self.assertNotIn("exclude", config)
        self.assertNotIn("{{", config)

    @unittest.skipUnless(shutil.which(os.environ.get("RUFF", "ruff")), "ruff not available")
    def test_fresh_vendored_install_passes_its_own_lint(self):
        target = self.install("--vendor", "--scaffold", "pk")
        ruff = shutil.which(os.environ.get("RUFF", "ruff"))
        for args in (["check", "."], ["format", "--check", "."]):
            proc = subprocess.run([ruff, *args], cwd=str(target), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    @unittest.skipUnless(shutil.which(os.environ.get("RUFF", "ruff")), "ruff not available")
    def test_files_passed_by_name_are_excluded_too(self):
        """An existing repository lints the changed files by name, which includes the copied scripts."""
        target = self.install("--vendor")
        ruff = shutil.which(os.environ.get("RUFF", "ruff"))
        files = sorted(str(p.relative_to(target)) for p in (target / ".github/scripts").glob("*.py"))
        self.assertTrue(files)
        for args in (["check"], ["format", "--check"]):
            proc = subprocess.run([ruff, *args, *files], cwd=str(target), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class SecretScanScopeTests(unittest.TestCase):
    def log_opts(self):
        text = (factory.ROOT / ".github/actions/secrets/action.yml").read_text()
        command = next(line for line in text.splitlines() if "ghcr.io/gitleaks/" in line)
        self.assertIn("--redact", command)  # values never reach the CI log
        self.assertIn("--verbose", command)  # but the file and commit do
        return re.search(r'--log-opts="([^"]+)"', text).group(1).split()

    def test_history_of_head_only_not_every_branch(self):
        env = {**os.environ, **InitTests.ENV}
        with tempfile.TemporaryDirectory() as tmp:

            def git(*args):
                return subprocess.run(
                    ["git", "-C", tmp, *args], env=env, check=True, capture_output=True, text=True
                )

            def commit(name):
                (Path(tmp) / name).write_text(name)
                git("add", name)
                git("commit", "-q", "-m", name)

            git("init", "-q")
            git("symbolic-ref", "HEAD", "refs/heads/main")
            commit("base")
            git("checkout", "-q", "-b", "other")
            commit("elsewhere")
            git("checkout", "-q", "-b", "pr", "main")
            commit("mine")
            seen = git("log", "--format=%s", *self.log_opts()).stdout.split()
        self.assertEqual(sorted(seen), ["base", "mine"])


class RulesetConditionTests(unittest.TestCase):
    def test_an_excluded_branch_is_drift(self):
        wanted = json.loads((factory.ROOT / factory.RULESET_PATH).read_text())
        actual = json.loads(json.dumps(wanted))
        self.assertEqual(factory.ruleset_drift(wanted, actual), [])
        actual["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
        self.assertTrue(any("conditions" in line for line in factory.ruleset_drift(wanted, actual)))


class HardeningTests(unittest.TestCase):
    """What the CI runs is fixed by digest, and the secret scan can neither write nor call out."""

    USES = re.compile(r"^\s*(?:#\s*)?(?:-\s+)?uses:\s*(\S+)(.*)$", re.MULTILINE)
    PINNED = re.compile(r"@[0-9a-f]{40}$")

    def third_party(self, text):
        return [(ref, rest) for ref, rest in self.USES.findall(text) if not ref.startswith(("./", "OWNER/"))]

    def sources(self):
        root = factory.ROOT
        return [
            *sorted((root / ".github").rglob("*.yml")),
            root / "guardrails/github/templates/guardrails.yml",
        ]

    def test_1_shipped_actions_are_pinned_to_a_commit_with_their_version(self):
        seen = 0
        for path in self.sources():
            for ref, rest in self.third_party(path.read_text()):
                seen += 1
                self.assertRegex(ref, self.PINNED, path.name)
                self.assertRegex(rest.strip(), r"^# v\d+\.\d+\.\d+$", "%s %s" % (path.name, ref))
        self.assertGreater(seen, 8)

    def test_2_generated_workflows_and_copied_actions_are_pinned(self):
        for extra in (
            (),
            ("--level", "starter"),
            ("--profile", "python"),
            ("--vendor",),
            ("--vendor", "--profile", "python"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                rc, lines = run(
                    "install",
                    "--harness",
                    "codex",
                    "--target",
                    tmp,
                    "--factory-repo",
                    "acme/soc-software-factory",
                    "--sha",
                    SHA1,
                    *extra,
                )
                self.assertEqual(rc, 0, lines)
                for path in (Path(tmp) / ".github").rglob("*.yml"):
                    for ref, _ in self.third_party(path.read_text()):
                        self.assertRegex(ref, self.PINNED, "%s %s" % (extra, path.name))
                workflow = (Path(tmp) / ".github/workflows/guardrails.yml").read_text()
                claim = "are pinned to commits too" if "--vendor" in extra else "factory had at that commit"
                self.assertIn(claim, workflow)

    def secrets_action(self):
        return (factory.ROOT / ".github/actions/secrets/action.yml").read_text()

    def test_3_the_scanner_image_is_pinned_by_digest(self):
        self.assertRegex(self.secrets_action(), r"default: v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}\n")

    def test_4_the_scan_has_no_network_and_a_read_only_repository(self):
        text = self.secrets_action()
        self.assertIn("docker run --rm --network none ", text)
        self.assertIn('-v "$PWD:/repo:ro"', text)

    def test_6_the_required_check_must_come_from_github_actions(self):
        wanted = json.loads((factory.ROOT / factory.RULESET_PATH).read_text())
        rule = next(r for r in wanted["rules"] if r["type"] == "required_status_checks")
        checks = rule["parameters"]["required_status_checks"]
        self.assertEqual(checks, [{"context": "guardrails", "integration_id": 15368}])

    def test_7_a_ruleset_accepting_any_source_is_reported_and_fixed(self):
        wanted = json.loads((factory.ROOT / factory.RULESET_PATH).read_text())
        for source in (None, 1):
            stored = json.loads(json.dumps(wanted))
            check = stored["rules"][3]["parameters"]["required_status_checks"][0]
            check.pop("integration_id", None)
            if source:
                check["integration_id"] = source
            fake = FakeGitHub(stored)
            with mock.patch.object(factory, "gh_api", fake):
                lines = []
                args = factory.build_parser().parse_args(["github-setup", "--repo", "acme/code"])
                self.assertEqual(factory.cmd_github_setup(args, lines.append), 1, lines)
                self.assertTrue(any("required_status_checks" in line for line in lines), lines)
                self.assertEqual(fake.writes, [])
                args = factory.build_parser().parse_args(["github-setup", "--repo", "acme/code", "--apply"])
                self.assertEqual(factory.cmd_github_setup(args, lines.append), 0, lines)
                self.assertEqual(fake.writes, [("PUT", "repos/acme/code/rulesets/7")])

    def test_8_doctor_reports_an_unpinned_workflow_and_update_replaces_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            run("install", "--harness", "codex", "--target", tmp, "--vendor", "--codeowner", "@alice")
            workflow = target / ".github/workflows/guardrails.yml"
            old = re.sub(r"(actions/checkout)@[0-9a-f]{40}.*", r"\1@v6", workflow.read_text())
            self.assertIn("actions/checkout@v6\n", old)
            workflow.write_text(old)
            lock_path = target / ".factory/lock.json"
            lock = json.loads(lock_path.read_text())
            lock["files"][".github/workflows/guardrails.yml"] = factory.file_digest(workflow)
            lock_path.write_text(json.dumps(lock))
            self.assertEqual(run("doctor", "--target", tmp)[0], 1)
            self.assertEqual(run("update", "--target", tmp)[0], 0)
            self.assertRegex(workflow.read_text(), r"actions/checkout@[0-9a-f]{40} # v")
            self.assertEqual(run("doctor", "--target", tmp)[0], 0)


class SkillTests(unittest.TestCase):
    def test_skills_have_a_name_matching_their_folder(self):
        for folder in ("soc-factory",):
            text = (factory.ROOT / "assets/skills" / folder / "SKILL.md").read_text()
            head = text.split("---")[1]
            self.assertIn("name: %s\n" % folder, head)
            self.assertIn("description: ", head)

    def test_install_writes_the_factory_skill_where_each_harness_reads_it(self):
        paths = {
            "claude-code": ".claude/skills/soc-factory/SKILL.md",
            "codex": ".agents/skills/soc-factory/SKILL.md",
            "copilot": ".github/skills/soc-factory/SKILL.md",
        }
        for tool, path in paths.items():
            with tempfile.TemporaryDirectory() as tmp:
                rc, _ = run("install", "--harness", tool, "--target", tmp, "--no-ci")
                self.assertEqual(rc, 0, tool)
                self.assertIn("soc-factory doctor", (Path(tmp) / path).read_text(), tool)
                lock = json.loads((Path(tmp) / ".factory/lock.json").read_text())
                self.assertIn(path, lock["files"])

    def test_codeowners_cover_the_skill_folders(self):
        for tool, folder in (("claude-code", "/.claude/"), ("codex", "/.agents/")):
            text = factory.codeowners_text({"codeowner": "@alice"}, tool)
            self.assertIn(folder, text)
