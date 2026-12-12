import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import check_protected_tests as pt  # noqa: E402

import factory  # noqa: E402

SHA1 = "a" * 40
SHA2 = "b" * 40


def quiet_main(argv):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return factory.main(argv)


def run(*argv):
    lines = []
    orig = factory.cmd_install, factory.cmd_update, factory.cmd_verify
    try:
        for name in ("cmd_install", "cmd_update", "cmd_verify"):
            fn = getattr(factory, name)
            setattr(factory, name, lambda a, log=None, _fn=fn: _fn(a, lines.append))
        # rebuild parser so set_defaults binds the patched functions
        args = factory.build_parser().parse_args(list(argv))
        return args.func(args), lines
    finally:
        factory.cmd_install, factory.cmd_update, factory.cmd_verify = orig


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
        self.assertEqual(
            set(lock["files"]),
            {
                "AGENTS.md",
                "CLAUDE.md",
                ".github/pull_request_template.md",
                ".github/workflows/guardrails.yml",
            },
        )
        self.assertNotIn("{{", workflow)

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
        rc = quiet_main(["install", "--tool", "codex", "--target", str(self.target)])
        self.assertEqual(rc, 1)
        self.assertFalse((self.target / ".factory").exists())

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


if __name__ == "__main__":
    unittest.main()


class FakeGitHub:
    """Stands in for `gh api`: one repository holding at most one ruleset."""

    def __init__(self, stored=None, drop=()):
        self.ruleset = None if stored is None else dict(stored, id=7)
        self.drop = drop  # parameters the "server" silently ignores when written
        self.writes = []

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
        if args[0].endswith("/rulesets"):
            return [] if self.ruleset is None else [{"id": 7, "name": self.ruleset["name"]}]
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
        import unittest.mock as mock

        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(quiet_main(["github-setup", "--repo", "acme/code"]), 1)
