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
    "scripts/check_cases.py": "soc_factory/toolkit/scripts/check_cases.py",
    "scripts/check_protected_tests.py": "soc_factory/toolkit/scripts/check_protected_tests.py",
    "scripts/check_trailers.py": "soc_factory/toolkit/scripts/check_trailers.py",
    "scripts/check_unicode.py": "soc_factory/toolkit/scripts/check_unicode.py",
    "scripts/policy.json": "soc_factory/toolkit/scripts/policy.json",
    "scripts/run_tests.py": "soc_factory/toolkit/scripts/run_tests.py",
    "assets": "soc_factory/toolkit/assets",
    "guardrails": "soc_factory/toolkit/guardrails",
    "harnesses/claude-code": "soc_factory/toolkit/harnesses/claude-code",
    "harnesses/copilot": "soc_factory/toolkit/harnesses/copilot",
    ".github/actions": "soc_factory/toolkit/.github/actions",
    "VERSION": "soc_factory/toolkit/VERSION",
}


def probe_paths(path_entry):
    """(PACKAGED, ROOT) printed by `soc_factory.paths` imported from `path_entry`, in an isolated Python."""
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); from soc_factory import paths; "
            "print(paths.PACKAGED); print(paths.ROOT)",
            str(path_entry),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    packaged, root = proc.stdout.splitlines()
    return packaged, root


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
        toolkit = Path(WHEEL["VERSION"]).parent.as_posix()  # soc_factory/toolkit
        self.assertIn('"%s/COMMIT"' % toolkit, (ROOT / "hatch_build.py").read_text())  # added by the hook

    def test_a_clone_finds_the_shipped_files_at_its_root(self):
        """Run from a clone, the package reads the shipped files where the clone has them."""
        self.assertEqual(probe_paths(ROOT / "src"), ("False", str(ROOT)))

    def test_an_installed_package_finds_the_shipped_files_in_its_toolkit(self):
        """Installed, the package reads the shipped files in the folder the wheel puts them in.

        The folder comes from the wheel's table, so `paths.py` and `pyproject.toml` cannot disagree. Only
        `__init__.py` and `paths.py` are copied: `paths.py` imports no other module of the package.
        """
        toolkit = Path(WHEEL["VERSION"]).parent  # soc_factory/toolkit
        # the second: an older wheel's folder, if left behind, is ignored
        for shipped in (toolkit, toolkit.parent / "data"):
            with self.subTest(folder=shipped.as_posix()), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / toolkit.parent
                (Path(tmp) / shipped).mkdir(parents=True)
                (Path(tmp) / shipped / "VERSION").write_text("0.0.0\n")
                for name in ("__init__.py", "paths.py"):
                    (package / name).write_text((ROOT / "src/soc_factory" / name).read_text())
                packaged, root = probe_paths(Path(tmp))
                if shipped == toolkit:
                    self.assertEqual((packaged, root), ("True", str((Path(tmp) / toolkit).resolve())))
                else:
                    self.assertEqual(packaged, "False")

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
