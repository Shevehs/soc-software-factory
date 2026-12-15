"""hatch_build.commit_of: the commit recorded in the package; what the package holds."""

import ast
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_hook():
    """Import hatch_build.py with a stand-in for hatchling, which the tests do not need."""
    interface = types.ModuleType("hatchling.builders.hooks.plugin.interface")
    interface.BuildHookInterface = object
    stubs = {
        name: types.ModuleType(name)
        for name in (
            "hatchling",
            "hatchling.builders",
            "hatchling.builders.hooks",
            "hatchling.builders.hooks.plugin",
        )
    }
    stubs[interface.__name__] = interface
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("hatch_build", ROOT / "hatch_build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, previous in saved.items():
            if previous is None:
                del sys.modules[name]
            else:
                sys.modules[name] = previous


class CommitOfTests(unittest.TestCase):
    def test_only_a_clean_checkout_of_its_own_has_a_commit(self):
        hook = load_hook()
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as tmp:

            def git(*args):
                return subprocess.run(
                    ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                    check=True,
                    capture_output=True,
                    text=True,
                    env=env,
                ).stdout.strip()

            self.assertIsNone(hook.commit_of(tmp))
            git("init", "-q")
            Path(tmp, "a").write_text("a")
            git("add", "a")
            git("commit", "-qm", "a")
            self.assertEqual(hook.commit_of(tmp), git("rev-parse", "HEAD"))
            Path(tmp, "untracked").write_text("x")
            self.assertIsNone(hook.commit_of(tmp))
            nested = Path(tmp, "nested")
            nested.mkdir()
            self.assertIsNone(hook.commit_of(str(nested)))  # the surrounding repository does not count


def wheel_mapping():
    """The force-include table of pyproject.toml, {source: path in the wheel}; text, as 3.9 has no tomllib."""
    mapping, inside = {}, False
    for line in (ROOT / "pyproject.toml").read_text().splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line.split("#")[0].strip() == "[tool.hatch.build.targets.wheel.force-include]"
            continue
        if inside and line and not line.startswith("#"):
            entry = re.fullmatch(r'"([^"]+)"\s*=\s*"([^"]+)"\s*(#.*)?', line)
            if entry is None:
                raise AssertionError("not read as a mapping: %s" % line)
            mapping[entry.group(1)] = entry.group(2)
    return mapping


# What the wheel holds (ADR 0013): the split may move these, never drop or add one unnoticed.
WHEEL = {
    "src/soc_factory": "soc_factory",
    "scripts/check_protected_tests.py": "soc_factory/data/scripts/check_protected_tests.py",
    "scripts/check_trailers.py": "soc_factory/data/scripts/check_trailers.py",
    "scripts/check_unicode.py": "soc_factory/data/scripts/check_unicode.py",
    "scripts/doctor.py": "soc_factory/data/scripts/doctor.py",
    "scripts/local_check.py": "soc_factory/data/scripts/local_check.py",
    "scripts/policy.json": "soc_factory/data/scripts/policy.json",
    "scripts/run_tests.py": "soc_factory/data/scripts/run_tests.py",
    "scripts/sync_report.py": "soc_factory/data/scripts/sync_report.py",
    "assets": "soc_factory/data/assets",
    "guardrails": "soc_factory/data/guardrails",
    "harnesses/claude-code": "soc_factory/data/harnesses/claude-code",
    "harnesses/copilot": "soc_factory/data/harnesses/copilot",
    ".github/actions": "soc_factory/data/.github/actions",
    "VERSION": "soc_factory/data/VERSION",
}


class WheelLayoutTests(unittest.TestCase):
    """The files of the package, kept in view while the installer is split (ADR 0013)."""

    def test_the_wheel_holds_the_expected_files(self):
        self.assertEqual(wheel_mapping(), WHEEL)
        for source in WHEEL:
            with self.subTest(source=source):
                self.assertTrue((ROOT / source).exists())
        for path in sorted((ROOT / "scripts").iterdir()):  # a new script is packaged, or left out on purpose
            if path.suffix in (".py", ".json") and path.name != "factory.py":
                self.assertIn("scripts/" + path.name, WHEEL)
        pyproject = (ROOT / "pyproject.toml").read_text()
        self.assertIn('soc-factory = "soc_factory.cli:main"', pyproject)  # the command
        self.assertIn('"soc_factory/data/COMMIT"', (ROOT / "hatch_build.py").read_text())  # added by the hook

    def test_a_clone_finds_the_shipped_files_at_its_root(self):
        """Run from a clone, the package reads the shipped files where the clone has them."""
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "from soc_factory import paths; print(paths.PACKAGED, paths.ROOT)",
                str(ROOT / "src"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(proc.stdout.split(" ", 1), ["False", "%s\n" % ROOT])

    def test_the_package_reads_its_paths_through_the_module(self):
        """`paths.ROOT`, never a copy: a test that changes the module must be seen by the code (ADR 0013)."""
        for path in sorted((ROOT / "src/soc_factory").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(), str(path))):
                if isinstance(node, ast.ImportFrom) and node.module == "soc_factory.paths":
                    self.fail("%s:%d copies names out of soc_factory.paths" % (path.name, node.lineno))

    def test_the_scripts_do_not_import_the_package(self):
        """The scripts are copied into repositories and run as `python3 -I`: the package is not there."""
        for path in sorted((ROOT / "scripts").glob("*.py")):
            if path.name == "factory.py":  # the entry of a clone
                continue
            for node in ast.walk(ast.parse(path.read_text(), str(path))):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""] if node.level == 0 else ["." * node.level]
                else:
                    continue
                for name in names:
                    self.assertFalse(
                        name.split(".")[0] == "soc_factory" or name.startswith("."),
                        "%s:%d imports %s" % (path.name, node.lineno, name),
                    )


if __name__ == "__main__":
    unittest.main()
