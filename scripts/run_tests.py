#!/usr/bin/env python3
"""Run a repository's Python tests in CI: install what it lists, then pytest or unittest.

Nothing to configure. `requirements.txt` and a `pyproject.toml` that describes a package are installed;
pytest is used when the tests need it. A run that finds no test fails.
"""

import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# unittest itself only reports "no test ran" as a failure from Python 3.12
UNITTEST = """
import os, sys, unittest

class Result(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.passed += 1

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        self.passed += err is None

argv = ['tests', 'discover', '-s', 'tests', '-v']
if os.path.isfile('tests/__init__.py'):
    argv += ['-t', '.']  # for relative imports
    sys.path.append(os.path.abspath('tests'))  # sibling imports; last, so no folder there hides a library
runner = unittest.TextTestRunner(resultclass=Result, verbosity=2)
result = unittest.main(module=None, argv=argv, testRunner=runner, exit=False).result
sys.exit(0 if result.passed and result.wasSuccessful() else 1)
"""
PYTEST_IMPORT = re.compile(r"^\s*(import pytest\b|from pytest\b)", re.MULTILINE)


def read(path):
    """Text of a file, empty when it is not there."""
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def test_files(root):
    """Files under `tests/` that unittest or pytest would take for tests."""
    tests = root / "tests"
    return sorted(set(tests.rglob("test*.py")) | set(tests.rglob("*_test.py")))


def installs(root):
    """Arguments of `pip install` for what the repository lists."""
    args = ["-r", "requirements.txt"] if (root / "requirements.txt").is_file() else []
    text = read(root / "pyproject.toml")
    if re.search(r"^\[build-system\]", text, re.MULTILINE):
        args.append(".")
    elif re.search(r"^\[project\]", text, re.MULTILINE):
        try:  # an application: its dependencies, without building it
            import tomllib
        except ImportError:  # before Python 3.11: the copy pip ships
            from pip._vendor import tomli as tomllib
        args += tomllib.loads(text).get("project", {}).get("dependencies", [])
    return args


def pytest_configured(root):
    """True when the repository configures pytest itself."""
    if (root / "pytest.ini").is_file() or (root / "conftest.py").is_file():
        return True
    return "[tool.pytest" in read(root / "pyproject.toml") or any((root / "tests").rglob("conftest.py"))


def unittest_would_skip(root, path):
    """True when unittest would pass over tests of this file in silence."""
    if not path.stem.isidentifier():  # unittest never loads it
        return True
    folder = path.parent
    while folder != root / "tests":  # unittest only descends into importable packages
        if not folder.name.isidentifier() or not (folder / "__init__.py").is_file():
            return True
        folder = folder.parent
    text = read(path)
    if path.name.endswith("_test.py") or PYTEST_IMPORT.search(text):
        return True
    try:
        nodes = list(ast.parse(text).body)
    except (SyntaxError, ValueError):
        return False  # unittest reports it as an error
    while nodes:
        node = nodes.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test"):
                return True  # a plain test function
        elif isinstance(node, ast.ClassDef):
            plain = not any("TestCase" in ast.dump(base) for base in node.bases)
            if plain and node.name.startswith("Test"):
                return True  # pytest runs unittest classes too, so a wrong guess costs nothing
        else:
            nodes.extend(ast.iter_child_nodes(node))  # under `if`, `try` and the like
    return False


def needs_pytest(root):
    """True when the repository is set up for pytest, or unittest would miss tests."""
    return pytest_configured(root) or any(unittest_would_skip(root, path) for path in test_files(root))


def main(argv=None):
    """Install what is listed, run the tests and return their exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("--pytest-version", required=True, help="exact pytest version, when pytest is needed")
    parser.add_argument("--index-url", default="", help="package index (internal mirror); empty = pip's own")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    packages, pytest = installs(root), needs_pytest(root)
    python = sys.executable
    env = dict(os.environ)
    paths = (root / "src", root)
    env["PYTHONPATH"] = os.pathsep.join(str(p) for p in paths if p.is_dir())
    with tempfile.TemporaryDirectory() as venv:
        if packages or pytest:
            subprocess.run([python, "-I", "-m", "venv", venv], check=True)
            python = str(Path(venv) / ("Scripts" if os.name == "nt" else "bin") / "python")
            pip = [python, "-m", "pip", "install", "--quiet"]
            if args.index_url:
                pip += ["--index-url", args.index_url]
            if packages:
                subprocess.run(pip + packages, cwd=root, check=True)
            if pytest:
                subprocess.run([*pip, "pytest==%s" % args.pytest_version], cwd=root, check=True)
        command = [python, "-c", UNITTEST]
        if pytest:
            command = [python, "-m", "pytest", "tests"]
            if not pytest_configured(root):  # the files unittest would take, too
                command += ["-o", "python_files=test*.py *_test.py"]
        return subprocess.run(command, cwd=root, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
