"""`check --staged` and the pre-commit hook (ADR 0004). Case numbers follow the list agreed before the code.

gitleaks is replaced by a stand-in: these tests prove what the command does with a scanner, not the real one.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soc_factory import errors  # noqa: E402
from soc_factory.diagnostics import local_check  # noqa: E402

BIDI = "\u202e"
SECRET = "FAKESECRET"  # noqa: S105 - not a secret: what the stand-in scanner looks for
FAKE_GITLEAKS = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
if [ "$1" = version ]; then echo 8.99.0; exit 0; fi
if [ -n "$FAKE_EXIT" ]; then exit "$FAKE_EXIT"; fi
if grep -rq FAKESECRET .; then echo "Secret: REDACTED"; exit 42; fi
exit 0
"""


def executable(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


class Repository(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.repo, self.bin, self.gitonly = base / "repo", base / "bin", base / "gitonly"
        for folder in (self.repo, self.bin, self.gitonly):
            folder.mkdir()
        (self.gitonly / "git").symlink_to(shutil.which("git"))
        self.scanner = executable(self.bin / "gitleaks", FAKE_GITLEAKS)
        self.log = base / "scanner.log"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.com",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.com",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            FAKE_LOG=str(self.log),
            PATH=os.pathsep.join([str(self.bin), str(self.gitonly), "/usr/bin", "/bin"]),
        )
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q", "-b", "main")

    def git(self, *args, check=True):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=check
        )

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def stage(self, name, text):
        self.write(name, text)
        self.git("add", "--", name)

    def command(self, *args):
        """(exit code, output) of the factory command, run on the repository."""
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/factory.py"), *args, "--target", str(self.repo)],
            capture_output=True,
            text=True,
        )
        return result.returncode, result.stdout + result.stderr

    def check(self):
        return self.command("check", "--staged")

    def commits(self):
        return self.git("rev-list", "--all", "--count").stdout.strip()


class StagedCheckTests(Repository):
    def test_01_clean_files_pass(self):
        self.stage("a.txt", "clean\n")
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"passed +secrets")
        self.assertRegex(out, r"passed +unicode")
        self.assertIn("8.99.0", out)

    def test_02_a_secret_fails_and_the_value_is_redacted(self):
        self.stage("a.txt", SECRET + "\n")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"failed +secrets")
        self.assertNotIn(SECRET, out)
        self.assertIn("--redact", self.log.read_text())

    def test_03_bidirectional_character_in_a_staged_file(self):
        self.stage("src/a.py", "ok\nbad " + BIDI + "\n")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("src/a.py:2:5", out)
        self.assertIn("U+202E", out)

    def test_04_bidirectional_character_in_a_file_name(self):
        self.stage("a" + BIDI + "b.txt", "clean\n")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn("file name", out)
        self.assertNotIn(BIDI, out)

    def test_05_reads_what_is_staged_not_the_working_copy(self):
        self.stage("a.txt", "bad " + BIDI + "\n")
        self.write("a.txt", "fixed\n")
        self.assertEqual(self.check()[0], 1)

    def test_06_ignores_what_is_not_staged(self):
        self.stage("a.txt", "clean\n")
        self.write("a.txt", "bad " + BIDI + "\n")
        self.write("untracked.txt", BIDI)
        rc, out = self.check()
        self.assertEqual(rc, 0, out)

    def test_07_a_missing_scanner_is_not_a_pass(self):
        self.stage("a.txt", "clean\n")
        os.environ["PATH"] = str(self.gitonly)
        rc, out = self.check()
        self.assertEqual(rc, 2, out)
        self.assertRegex(out, r"not run +secrets")
        self.assertIn("brew install gitleaks", out)
        self.assertRegex(out, r"passed +unicode")

    def test_08_a_scanner_inside_the_repository_is_never_executed(self):
        marker = self.repo / "ran"
        (self.repo / "tools").mkdir()
        executable(self.repo / "tools/gitleaks", "#!/bin/sh\ntouch '%s'\n" % marker)
        self.stage("a.txt", "clean\n")
        os.environ["PATH"] = os.pathsep.join(
            [str(self.repo / "tools"), str(self.gitonly), "/usr/bin", "/bin"]
        )
        rc, out = self.check()
        self.assertEqual(rc, 2, out)
        self.assertIn("inside the repository", out)
        self.assertFalse(marker.exists())

    def test_09_the_repository_cannot_switch_the_checks_off(self):
        self.write(".factory/lock.json", '{"params": {"level": "starter", "no_ci": true}}')
        self.write(".github/workflows/guardrails.yml", "jobs: {}\n")
        self.stage("a.txt", SECRET + " " + BIDI + "\n")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"failed +secrets")
        self.assertRegex(out, r"failed +unicode")

    def test_10_the_repository_configuration_cannot_make_git_run_a_program(self):
        marker = Path(self._tmp.name) / "ran"
        program = executable(Path(self._tmp.name) / "evil", "#!/bin/sh\ntouch '%s'\n" % marker)
        self.stage("a.txt", "clean\n")
        self.git("config", "core.fsmonitor", str(program))
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertFalse(marker.exists())
        self.git("config", "--unset", "core.fsmonitor")
        included = Path(self._tmp.name) / "included"
        included.write_text('[diff "evil"]\n\ttextconv = %s\n' % program)
        self.git("config", "include.path", str(included))
        self.stage(".gitattributes", "* diff=evil\n")
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertFalse(marker.exists())

    def test_11_nothing_is_changed(self):
        self.stage("a.txt", SECRET + "\n")
        self.write("b.txt", "untracked\n")

        def state():
            files = {str(p): p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
            return files

        before = state()
        self.check()
        self.assertEqual(state(), before)

    def test_12_first_commit_of_an_empty_repository(self):
        self.assertEqual(self.commits(), "0")
        self.stage("a.txt", BIDI)
        self.assertEqual(self.check()[0], 1)

    def test_14_suppression_files_are_named(self):
        self.stage(".gitleaksignore", "x\n")
        self.stage(".gitleaks.toml", "title = 'x'\n")
        self.stage("a.txt", "clean\n")
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertIn(".gitleaksignore", out)
        self.assertIn(".gitleaks.toml", out)
        self.assertIn("--config", self.log.read_text())

    def test_git_settings_and_attributes_cannot_hide_a_staged_secret(self):
        self.git("config", "color.diff", "always")
        self.stage(".gitattributes", "* -diff\n")
        self.stage("sub/a.env", SECRET + "\n")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)

    def test_a_scanner_error_is_not_a_pass(self):
        self.stage("a.txt", "clean\n")
        os.environ["FAKE_EXIT"] = "1"
        rc, out = self.check()
        self.assertEqual(rc, 2, out)
        self.assertRegex(out, r"not run +secrets")

    def test_a_staged_file_that_cannot_be_read_is_not_a_pass(self):
        self.stage("a.txt", "gone\n")
        oid = self.git("rev-parse", ":a.txt").stdout.strip()
        (self.repo / ".git/objects" / oid[:2] / oid[2:]).unlink()
        rc, out = self.check()
        self.assertEqual(rc, 2, out)
        self.assertNotRegex(out, r"passed")

    def test_links_are_not_followed(self):
        (self.repo / "link").symlink_to("/etc/hosts")
        self.git("add", "link")
        rc, out = self.check()
        self.assertEqual(rc, 0, out)

    def test_plain_check_is_not_built_yet(self):
        rc, out = self.command("check")
        self.assertEqual(rc, 1)
        self.assertIn("--staged", out)


class HookTests(Repository):
    def hook(self):
        return self.repo / ".git/hooks/pre-commit"

    def install(self):
        rc, out = self.command("hook", "install")
        self.assertEqual(rc, 0, out)

    def commit(self, *args):
        return self.git("commit", "-q", "-m", "x", *args, check=False)

    def test_13_git_commit_with_paths_checks_the_index_of_that_commit(self):
        self.stage("a.txt", "clean\n")
        self.stage("b.txt", "clean\n")
        self.assertEqual(self.commit().returncode, 0)
        self.install()
        self.write("a.txt", "bad " + BIDI + "\n")  # not staged: only `git commit a.txt` takes it
        self.assertNotEqual(self.commit("a.txt").returncode, 0)
        self.write("a.txt", "fine\n")
        self.stage("b.txt", "bad " + BIDI + "\n")  # staged, but left out of this commit
        result = self.commit("a.txt")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_15_install_writes_an_executable_hook_with_full_paths(self):
        self.install()
        text = self.hook().read_text()
        self.assertTrue(os.access(self.hook(), os.X_OK))
        self.assertIn(str(ROOT / "scripts/factory.py"), text)
        self.assertIn(sys.executable, text)

    def test_16_a_commit_with_a_secret_or_a_bad_character_is_not_created(self):
        self.install()
        for content in (SECRET, BIDI):
            self.stage("a.txt", content + "\n")
            result = self.commit()
            self.assertNotEqual(result.returncode, 0, content)
            self.assertEqual(self.commits(), "0")

    def test_17_a_clean_commit_is_created(self):
        self.install()
        self.stage("a.txt", "clean\n")
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.commits(), "1")

    def test_18_a_scanner_or_command_removed_later_blocks_with_the_reason(self):
        self.install()
        self.stage("a.txt", "clean\n")
        self.scanner.unlink()
        path = os.environ["PATH"]
        os.environ["PATH"] = os.pathsep.join([str(self.gitonly), "/usr/bin", "/bin"])
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gitleaks", result.stderr + result.stdout)
        executable(self.scanner, FAKE_GITLEAKS)
        os.environ["PATH"] = path
        local_check.install(self.repo, ["/nowhere/soc-factory"], errors.FactoryError, lambda line: None)
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("/nowhere/soc-factory is gone", result.stderr)

    def test_19_nothing_is_installed_without_a_scanner(self):
        os.environ["PATH"] = str(self.gitonly)
        rc, out = self.command("hook", "install")
        self.assertEqual(rc, 1, out)
        self.assertIn("brew install gitleaks", out)
        self.assertFalse(self.hook().exists())

    def test_20_another_hook_is_left_alone(self):
        executable(self.hook(), "#!/bin/sh\necho mine\n")
        rc, out = self.command("hook", "install")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.hook().read_text(), "#!/bin/sh\necho mine\n")

    def test_21_a_hooks_path_elsewhere_is_refused(self):
        for value in ("tracked-hooks", str(Path(self._tmp.name) / "elsewhere")):
            self.git("config", "core.hooksPath", value)
            rc, out = self.command("hook", "install")
            self.assertEqual(rc, 1, out)
            self.assertIn("core.hooksPath", out)
        self.assertFalse(self.hook().exists())

    def test_a_hook_the_user_wrote_or_edited_is_left_alone(self):
        mine = "#!/bin/sh\n# calls after the # soc-factory pre-commit hook\necho mine\n"
        executable(self.hook(), mine)
        self.assertEqual(self.command("hook", "install")[0], 1)
        self.assertEqual(self.hook().read_text(), mine)
        self.hook().unlink()
        self.install()
        edited = self.hook().read_text() + "echo more\n"
        self.hook().write_text(edited)
        for action in ("install", "uninstall"):
            self.assertEqual(self.command("hook", action)[0], 1, action)
        self.assertEqual(self.hook().read_text(), edited)

    def test_a_linked_hooks_folder_is_refused(self):
        hooks = self.repo / ".git/hooks"
        shutil.rmtree(hooks, ignore_errors=True)
        (self.repo / "tracked").mkdir()
        hooks.symlink_to(self.repo / "tracked")
        self.assertEqual(self.command("hook", "install")[0], 1)
        self.assertEqual(list((self.repo / "tracked").iterdir()), [])

    def test_a_hook_never_runs_a_file_of_the_repository(self):
        inner = executable(self.write("tools/soc-factory", ""), "#!/bin/sh\n")
        (self.repo / "outside").symlink_to(sys.executable)
        for command in ([str(inner)], [str(self.repo / "outside"), "x.py"]):
            with self.assertRaises(errors.FactoryError):
                local_check.install(self.repo, command, errors.FactoryError, lambda line: None)
        self.assertFalse(self.hook().exists())

    def test_a_hook_never_runs_a_file_of_another_work_tree(self):
        self.stage("a.txt", "clean\n")
        self.assertEqual(self.commit().returncode, 0)
        other = Path(self._tmp.name) / "other"
        self.git("worktree", "add", "-q", str(other))
        inner = executable(self.write("soc-factory", ""), "#!/bin/sh\n")
        with self.assertRaises(errors.FactoryError):
            local_check.install(other, [str(inner)], errors.FactoryError, lambda line: None)
        self.assertFalse(self.hook().exists())

    def test_git_calls_never_fetch(self):
        self.assertEqual(local_check.NO_FETCH, {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""})
        with mock.patch.object(local_check.subprocess, "run") as run:
            local_check.git(self.repo, "status")
        self.assertEqual(run.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(run.call_args.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")

    def test_22_install_twice_keeps_one_hook(self):
        self.install()
        first = self.hook().read_text()
        self.install()
        self.assertEqual(self.hook().read_text(), first)

    def test_23_uninstall_removes_only_our_hook(self):
        self.install()
        self.assertEqual(self.command("hook", "uninstall")[0], 0)
        self.assertFalse(self.hook().exists())
        executable(self.hook(), "#!/bin/sh\necho mine\n")
        rc, out = self.command("hook", "uninstall")
        self.assertEqual(rc, 1, out)
        self.assertTrue(self.hook().exists())

    def test_24_doctor_warns_when_git_would_not_run_the_hook(self):
        self.assertEqual(self.command("install", "--harness", "codex", "--codeowner", "@a")[0], 0)
        rc, out = self.command("doctor")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"WARN +no pre-commit hook")
        self.install()
        self.assertNotIn("pre-commit hook", self.command("doctor")[1])
        self.git("config", "core.hooksPath", "elsewhere")
        rc, out = self.command("doctor")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"WARN +no pre-commit hook")


if __name__ == "__main__":
    unittest.main()
