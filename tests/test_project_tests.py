"""CI runs a repository's Python tests: the installed job, its runner, and update/doctor."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import run_tests  # noqa: E402
from test_factory import SHA1, run  # noqa: E402

from soc_factory import errors, profiles, render  # noqa: E402

WORKFLOW = ".github/workflows/guardrails.yml"
ACTION = ".github/factory/actions/tests/action.yml"
RUNNER = ".github/scripts/run_tests.py"
PASSING = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)

    def write(self, rel, text):
        (self.target / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.target / rel).write_text(text, encoding="utf-8")

    def install(self, *extra):
        return run("install", "--tool", "codex", "--target", str(self.target), *extra)

    def update(self, *extra):
        return run("update", "--target", str(self.target), *extra)

    def workflow(self):
        return (self.target / WORKFLOW).read_text()

    def job(self, name):
        match = re.search(r"(?m)^  %s:\n((?:(?:    .*)?\n)+)" % name, self.workflow())
        return match.group(1) if match else None

    def params(self):
        return json.loads((self.target / ".factory/lock.json").read_text())["params"]


class JobTests(Case):
    def test_1_a_job_only_when_there_are_python_tests(self):
        self.install()
        self.assertIsNone(self.job("tests"))
        self.assertNotIn("needs:", self.workflow())
        self.assertFalse((self.target / ACTION).exists())
        self.assertNotIn("tests", self.params())

    def test_1_with_tests_the_job_and_its_runner_are_installed(self):
        self.write("tests/unit/test_a.py", PASSING)
        self.install()
        self.assertIn("./.github/factory/actions/tests", self.job("tests"))
        self.assertTrue((self.target / ACTION).is_file())
        self.assertTrue((self.target / RUNNER).is_file())

    def test_1_starter_level_and_scaffold_get_it_too(self):
        self.write("tests/test_a.py", PASSING)
        self.install("--level", "starter")
        self.assertIsNotNone(self.job("tests"))
        scaffolded = self.target / "new"
        scaffolded.mkdir()
        run(
            "install",
            "--tool",
            "codex",
            "--target",
            str(scaffolded),
            "--profile",
            "python",
            "--scaffold",
            "pkg",
        )
        self.assertIn("\n  tests:\n", (scaffolded / WORKFLOW).read_text())

    def test_2_the_job_only_reads_and_keeps_no_credentials(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        job = self.job("tests")
        self.assertIn("permissions:\n      contents: read\n    steps:", job)
        self.assertNotIn("write", job)
        self.assertIn("persist-credentials: false", job)
        self.assertIn("timeout-minutes: 15\n", job)  # a hanging test would otherwise run for hours
        self.assertRegex(job, r"actions/checkout@[0-9a-f]{40}")

    def test_3_guardrails_fails_unless_the_tests_succeeded(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        job = self.job("guardrails")
        self.assertIn("needs: tests\n", job)
        self.assertIn("if: ${{ always() }}\n", job)  # a skipped required check would let the merge through
        self.assertIn("if: ${{ needs.tests.result != 'success' }}\n        run: exit 1", job)


class VersionTests(Case):
    def setUp(self):
        super().setUp()
        self.write("tests/test_a.py", PASSING)

    def pinned(self):
        return re.search(r'python-version: "([^"]*)"', self.job("tests")).group(1)

    def test_1_the_version_comes_from_the_repository_in_order(self):
        for files, expected in (
            ({}, "3.11"),
            ({"pyproject.toml": '[project]\nrequires-python = ">=3.12,<3.14"\n'}, "3.12"),
            ({"pyproject.toml": "[project]\nrequires-python = '~=3.10'\n"}, "3.10"),
            (
                {".python-version": "3.13.1\n", "pyproject.toml": '[project]\nrequires-python = ">=3.9"\n'},
                "3.13.1",
            ),
        ):
            with self.subTest(files=files):
                for rel, text in files.items():
                    self.write(rel, text)
                self.assertEqual(profiles.detect_python(self.target, "py311"), expected)
                for rel in files:
                    (self.target / rel).unlink()
        self.assertEqual(profiles.detect_python(self.target, "py312"), "3.12")

    def test_2_the_job_sets_up_that_version_with_a_pinned_action(self):
        self.write(".python-version", "3.12\n")
        self.install()
        self.assertRegex(self.job("tests"), r"actions/setup-python@[0-9a-f]{40}")
        self.assertEqual(self.pinned(), "3.12")

    def test_3_anything_but_a_version_number_is_ignored(self):
        for text in ('3.12"\n          run: x\n', "my-env\n", "pypy3.10\n", "2.7\n"):
            with self.subTest(text=text):
                self.write(".python-version", text.split("\n")[0] + "\n")
                self.assertEqual(profiles.detect_python(self.target, "py311"), "3.11")
        self.install()
        lock = self.target / ".factory/lock.json"
        data = json.loads(lock.read_text())
        data["params"]["test_python"] = '3.11"\n  evil: true'
        lock.write_text(json.dumps(data))
        with self.assertRaises(errors.FactoryError):
            render.render(data["params"])

    def test_4_update_reads_it_again_and_says_so(self):
        self.install()
        self.write(".python-version", "3.13\n")
        _, lines = self.update()
        self.assertEqual(self.pinned(), "3.13")
        self.assertIn("3.13 (was 3.11)", "\n".join(lines))

    def test_5_doctor_fails_on_a_hand_edited_version(self):
        self.install()
        path = self.target / WORKFLOW
        path.write_text(path.read_text().replace('python-version: "3.11"', 'python-version: "3.13"'))
        rc, _ = run("doctor", "--target", str(self.target))
        self.assertEqual(rc, 1)

    def test_6_nothing_below_3_9_and_it_says_so(self):
        self.write("pyproject.toml", '[project]\nrequires-python = ">=3.6"\n')
        _, lines = self.install()
        self.assertEqual(self.pinned(), "3.9")
        self.assertIn("3.9 instead of 3.6", "\n".join(lines))

    def test_4_a_changed_workflow_is_not_reported_as_using_the_new_version(self):
        self.install()
        path = self.target / WORKFLOW
        path.write_text(path.read_text() + "# ours\n")
        self.write(".python-version", "3.13\n")
        _, lines = self.update()
        text = "\n".join(lines)
        self.assertNotIn("now run on", text)
        self.assertIn("by hand", text)

    def test_6_an_older_python_gets_an_older_pytest(self):
        for version, pytest in (("3.9", "8.4.2"), ("3.10", profiles.PYTEST_VERSION)):
            with self.subTest(version=version):
                self.write(".python-version", version + "\n")
                self.install() if not (self.target / WORKFLOW).exists() else self.update()
                self.assertIn('pytest-version: "%s"' % pytest, self.job("tests"))


class RunnerTests(Case):
    def runner(self):
        script = str(Path(run_tests.__file__))
        return subprocess.run(
            [sys.executable, "-I", script, "--root", str(self.target), "--pytest-version", "0"],
            capture_output=True,
            text=True,
        )

    def test_3_a_failing_test_fails_and_a_passing_one_passes(self):
        self.write("tests/test_a.py", PASSING)
        self.assertEqual(self.runner().returncode, 0)
        self.write("tests/test_b.py", PASSING.replace("pass\n", "self.fail()\n"))
        self.assertNotEqual(self.runner().returncode, 0)

    def test_3_no_failing_test_goes_unnoticed(self):
        """Layouts unittest would skip in silence go to pytest, which is not installed here: never a pass."""
        self.write("tests/test_a.py", PASSING)
        for rel, text in (
            ("tests/test-b.py", PASSING),  # unittest never loads it
            ("tests/unit/test_b.py", PASSING),  # no __init__.py
            ("tests/my-tests/test_b.py", PASSING),  # not importable by name
            ("tests/test_c.py", "class TestThing:\n    def test_x(self):\n        assert False\n"),
            ("tests/test_c.py", "if True:\n    def test_x():\n        assert False\n"),
        ):
            with self.subTest(rel=rel, text=text):
                self.write(rel, text)
                self.assertTrue(run_tests.needs_pytest(self.target))
                (self.target / rel).unlink()

    def test_3_a_test_package_may_use_relative_imports(self):
        self.write("tests/__init__.py", "")
        self.write("tests/helpers.py", "X = 1\n")
        self.write("tests/test_a.py", "from .helpers import X\n" + PASSING)
        self.assertEqual(self.runner().returncode, 0)
        self.write("tests/test_b.py", "import helpers\n" + PASSING)  # the other style keeps working
        self.assertEqual(self.runner().returncode, 0)

    def test_3_a_test_folder_does_not_hide_the_standard_library(self):
        self.write("tests/__init__.py", "")
        self.write("tests/email/__init__.py", "")
        self.write("tests/email/test_a.py", "import email.utils\n" + PASSING)
        self.assertEqual(self.runner().returncode, 0)

    def test_3_the_same_without_a_test_package(self):
        self.write("tests/email/__init__.py", "")
        self.write("tests/email/test_a.py", PASSING)
        self.assertEqual(self.runner().returncode, 0)

    def test_4_some_skips_beside_passing_tests_pass(self):
        skipped_class = (
            "class S(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
            "        raise unittest.SkipTest('x')\n    def test_a(self):\n        pass\n"
        )
        skipped_subtests = (
            "class U(unittest.TestCase):\n    def test_s(self):\n        for i in range(3):\n"
            "            with self.subTest(i=i):\n                self.skipTest('x')\n"
        )
        for extra in (skipped_class, skipped_subtests):
            self.write("tests/test_a.py", PASSING + "    def test_two(self):\n        pass\n\n" + extra)
            self.assertEqual(self.runner().returncode, 0, extra)

    def test_4_only_skipped_tests_is_a_failure(self):
        self.write(
            "tests/test_a.py", PASSING.replace("    def test_ok", "    @unittest.skip('x')\n    def test_ok")
        )
        self.assertNotEqual(self.runner().returncode, 0)

    def test_4_no_test_to_run_is_a_failure(self):
        self.write("tests/test_a.py", "x = 1\n")
        self.assertNotEqual(self.runner().returncode, 0)

    def test_8_listed_dependencies_are_installed(self):
        self.assertEqual(run_tests.installs(self.target), [])
        self.write("requirements.txt", "requests\n")
        self.write("pyproject.toml", "[tool.ruff]\nline-length = 100\n")
        self.assertEqual(run_tests.installs(self.target), ["-r", "requirements.txt"])
        self.write("pyproject.toml", "[build-system]\nrequires = []\n\n[project]\nname = 'x'\n")
        self.assertEqual(run_tests.installs(self.target), ["-r", "requirements.txt", "."])

    def test_8_an_application_gets_its_dependencies_without_being_built(self):
        self.write("pyproject.toml", "[project]\nname = 'x'\ndependencies = ['requests>=2']\n")
        self.assertEqual(run_tests.installs(self.target), ["requests>=2"])

    def test_8_pytest_only_when_the_tests_need_it(self):
        self.write("tests/test_a.py", PASSING)
        self.assertFalse(run_tests.needs_pytest(self.target))
        for rel, text in (
            ("tests/test_b.py", "def test_x():\n    assert True\n"),
            ("tests/test_b.py", "import pytest\n"),
            ("tests/conftest.py", ""),
            ("tests/b_test.py", ""),
            ("pytest.ini", "[pytest]\n"),
            ("pyproject.toml", "[tool.pytest.ini_options]\n"),
        ):
            with self.subTest(rel=rel, text=text):
                self.write(rel, text)
                self.assertTrue(run_tests.needs_pytest(self.target))
                (self.target / rel).unlink()


class LifecycleTests(Case):
    def test_5_no_tests_turns_it_off_and_is_remembered(self):
        self.write("tests/test_a.py", PASSING)
        self.install("--no-tests")
        self.assertIsNone(self.job("tests"))
        self.update()
        self.assertIsNone(self.job("tests"))
        self.assertTrue(self.params()["no_tests"])

    def test_5_update_can_turn_it_off(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        rc, _ = self.update("--no-tests")
        self.assertEqual(rc, 0)
        self.assertIsNone(self.job("tests"))
        self.assertNotIn("tests", self.params())

    def test_5_turning_it_off_removes_what_only_the_tests_used(self):
        self.write("tests/test_a.py", PASSING)
        self.install("--profile", "python")
        self.update("--no-tests")
        self.assertFalse((self.target / RUNNER).exists())
        self.assertFalse((self.target / ACTION).exists())
        rc, lines = run("verify", "--target", str(self.target))
        self.assertEqual(rc, 0, lines)

    def test_6_a_changed_workflow_is_not_reported_as_running_them(self):
        self.install()
        path = self.target / WORKFLOW
        path.write_text(path.read_text() + "# ours\n")
        self.write("tests/test_a.py", PASSING)
        _, lines = self.update()
        text = "\n".join(lines)
        self.assertNotIn("CI now runs them", text)
        self.assertIn("by hand", text)

    def test_6_a_deleted_workflow_does_not_stop_the_update(self):
        self.install()
        (self.target / WORKFLOW).unlink()
        self.write("tests/test_a.py", PASSING)
        _, lines = self.update()
        self.assertTrue(self.params()["tests"])  # the lock file was saved
        self.assertIn("--restore", "\n".join(lines))

    def test_5_a_dry_run_says_what_the_real_run_would_do(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        _, lines = self.update("--no-tests", "--dry-run")
        text = "\n".join(lines)
        self.assertNotIn("by hand", text)
        self.assertIn("remove %s" % RUNNER, text)
        self.assertTrue((self.target / RUNNER).is_file())

    def test_5_files_a_changed_workflow_still_calls_are_kept(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        path = self.target / WORKFLOW
        path.write_text(path.read_text() + "# ours\n")
        _, lines = self.update("--no-tests")
        self.assertTrue((self.target / ACTION).is_file())
        self.assertTrue((self.target / RUNNER).is_file())
        self.assertIn("by hand", "\n".join(lines))

    def test_6_update_adds_the_job_and_says_so(self):
        self.install()
        self.write("tests/test_a.py", PASSING)
        _, lines = self.update()
        self.assertIsNotNone(self.job("tests"))
        self.assertTrue((self.target / RUNNER).is_file())
        self.assertIn("--no-tests", "\n".join(lines))

    def test_6_removing_the_tests_does_not_remove_the_job(self):
        self.write("tests/test_a.py", PASSING)
        self.install()
        (self.target / "tests/test_a.py").unlink()
        self.update()
        self.assertIsNotNone(self.job("tests"))

    def test_6_pinned_actions_need_a_commit_that_has_the_action(self):
        self.install("--factory-repo", "acme/factory", "--sha", SHA1)
        self.write("tests/test_a.py", PASSING)
        _, lines = self.update()
        self.assertIsNone(self.job("tests"))
        self.assertIn("--sha", "\n".join(lines))
        self.update("--sha", "b" * 40)
        self.assertIn("acme/factory/.github/actions/tests@" + "b" * 40, self.job("tests"))

    def test_7_doctor_fails_on_an_edited_job_and_warns_without_one(self):
        _, lines = (self.install(), run("doctor", "--target", str(self.target)))[1]
        self.assertIn("tests are not run", "\n".join(lines))
        other = self.target / "other"
        (other / "tests").mkdir(parents=True)
        (other / "tests/test_a.py").write_text(PASSING)
        run("install", "--tool", "codex", "--target", str(other))
        _, lines = run("doctor", "--target", str(other))
        self.assertNotIn("tests are not run", "\n".join(lines))
        path = other / WORKFLOW
        path.write_text(path.read_text().replace("needs.tests.result != 'success'", "false"))
        rc, lines = run("doctor", "--target", str(other))
        self.assertEqual(rc, 1)
        self.assertIn(WORKFLOW, "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
