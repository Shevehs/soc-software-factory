#!/usr/bin/env python3
"""Run a repository's Python tests in CI: install what it lists, then pytest or unittest.

Nothing to configure. `requirements.txt` and a `pyproject.toml` that describes a package are installed;
pytest is used when the tests need it. A run that finds no test fails.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# unittest itself only reports "no test ran" as a failure from Python 3.12
UNITTEST = (
    "import sys, unittest\n"
    "argv = ['tests', 'discover', '-s', 'tests', '-v']\n"
    "result = unittest.main(module=None, argv=argv, exit=False).result\n"
    "sys.exit(0 if result.testsRun and result.wasSuccessful() else 1)\n"
)
PYTEST_USE = re.compile(r"^(import pytest\b|from pytest\b|(async )?def test_)", re.MULTILINE)


def read(path):
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def test_files(root):
    tests = root / "tests"
    return sorted(set(tests.rglob("test*.py")) | set(tests.rglob("*_test.py")))


def installs(root):
    """Arguments of `pip install` for what the repository lists."""
    args = ["-r", "requirements.txt"] if (root / "requirements.txt").is_file() else []
    if re.search(r"^\[(project|build-system)\]", read(root / "pyproject.toml"), re.MULTILINE):
        args.append(".")
    return args


def needs_pytest(root):
    """True when unittest would miss tests: pytest configuration or imports, plain test functions, *_test.py."""
    if (root / "pytest.ini").is_file() or (root / "conftest.py").is_file():
        return True
    if "[tool.pytest" in read(root / "pyproject.toml"):
        return True
    if list((root / "tests").rglob("conftest.py")):
        return True
    return any(p.name.endswith("_test.py") or PYTEST_USE.search(read(p)) for p in test_files(root))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("--pytest-version", required=True, help="exact pytest version, when pytest is needed")
    parser.add_argument("--index-url", default="", help="package index (internal mirror); empty = pip's own")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    packages, pytest = installs(root), needs_pytest(root)
    python = sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(str(p) for p in (root / "src", root) if p.is_dir())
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
        command = [python, "-m", "pytest", "tests"] if pytest else [python, "-c", UNITTEST]
        return subprocess.run(command, cwd=root, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
