"""The Python profile: tests in CI, the linter and its exclusions, the profile's files."""

import re

from soc_factory import copies, paths
from soc_factory.harnesses import claude_code, copilot

PACKAGE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
TARGET_RE = re.compile(r"^py3\d{1,2}$")
PROFILES = {"python": {"dir": "assets/profiles/python", "protect": "ruff.toml Makefile"}}
# The pins below are in code, so a bump is a code change. Not decided: moving them to a data file in the
# profile's folder (assets/profiles/python/), so a bump changes data only; to weigh with a second profile.
RUFF_VERSION = "0.17.7"  # pinned; bump with a reviewed change
PYTEST_VERSION = "9.2.0"  # pinned; bump with a reviewed change
OLD_PYTEST_VERSION = "8.4.2"  # the last to support Python 3.9
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0"
PYTHON_RE = re.compile(r"^3\.\d{1,2}(\.\d{1,3})?$")


def lint_exclude(params):
    """ruff setting that skips the files the factory copies: its own CI lints them."""
    skipped = []
    guard = {"claude-code": claude_code.CLAUDE_GUARD, "copilot": copilot.COPILOT_GUARD}.get(params["tool"])
    if guard:
        skipped.append(guard)
    if params.get("vendor"):
        scripts = copies.ALL_SCRIPTS + ((copies.TEST_SCRIPT,) if params.get("tests") else ())
        skipped += ["%s/%s" % (copies.VENDOR_SCRIPTS, name) for name in scripts if name.endswith(".py")]
    if not skipped:
        return ""
    names = "".join('    "%s",\n' % name for name in skipped)
    comment = (
        "# copied from the factory and checked there; your own files in those folders are still linted\n"
    )
    # force-exclude: CI passes the changed files by name, and ruff would lint them despite the exclusion
    return "%sforce-exclude = true\nextend-exclude = [\n%s]\n" % (comment, names)


def profile_files(params):
    """Files of the selected profile: config always, directory layout only with --scaffold."""
    base = paths.ROOT / PROFILES[params["profile"]]["dir"]
    target = params.get("python_target") or "py311"
    package = params.get("scaffold") or ""
    subs = {
        "{{PYTHON_TARGET}}": target,
        "{{PYTHON_REQUIRES}}": "%s.%s" % (target[2], target[3:]),
        "{{PACKAGE}}": package,
        "{{EXCLUDE}}\n": lint_exclude(params),
    }

    def fill(text):
        for key, value in subs.items():
            text = text.replace(key, value)
        return text

    files = {
        "ruff.toml": fill((base / "ruff.toml.tmpl").read_text(encoding="utf-8")),
        "Makefile": fill((base / "Makefile.tmpl").read_text(encoding="utf-8")),
    }
    if package:
        scaffold = base / "scaffold"
        for path in sorted(p for p in scaffold.rglob("*.tmpl") if p.is_file()):
            rel = path.relative_to(scaffold).as_posix()[: -len(".tmpl")]
            rel = rel.replace("__PACKAGE__", package)
            if rel == "gitignore":
                rel = ".gitignore"
            files[rel] = fill(path.read_text(encoding="utf-8"))
    return files


def has_tests(target):
    """True when `tests/` holds Python test files."""
    tests = target / "tests"
    return any(next(tests.rglob(pattern), None) for pattern in ("test*.py", "*_test.py"))


def detect_python(target, python_target, log=print):
    """The Python version the repository says it uses, for the tests job.

    `.python-version` first, then the lowest version `requires-python` allows, then the profile's setting.
    Only a plain version number is taken: the value ends up in the workflow. Nothing below 3.9, which is the
    oldest the runner and pytest both handle.
    """

    def read(name):
        path = target / name
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    found = read(".python-version").split("\n")[0].strip()
    if not PYTHON_RE.fullmatch(found):
        declared = re.search(r"""(?m)^requires-python\s*=\s*["']([^"']*)["']""", read("pyproject.toml"))
        lowest = declared and re.search(r"(?:>=|~=|==)\s*(3\.\d{1,2})", declared.group(1))
        target_version = python_target or "py311"
        found = lowest.group(1) if lowest else "%s.%s" % (target_version[2], target_version[3:])
    if int(found.split(".")[1]) < 9:
        log("tests run on Python 3.9 instead of %s, which is no longer supported" % found)
        return "3.9"
    return found


def add_tests_job(workflow, params):
    """Run the project's tests in a read-only job that the required `guardrails` job depends on.

    `guardrails` runs even when the tests fail or are cancelled: GitHub counts a skipped required check
    as passed.
    """
    checkout = re.search(r"- uses: (actions/checkout@.*)", workflow).group(1)
    python = params.get("test_python") or "3.11"
    pytest = OLD_PYTEST_VERSION if int(python.split(".")[1]) < 10 else PYTEST_VERSION
    job = [
        "  tests:",
        "    runs-on: ubuntu-latest",
        "    timeout-minutes: 15",
        "    permissions:",
        "      contents: read",
        "    steps:",
        "      - uses: %s" % checkout,
        "        with:",
        "          persist-credentials: false",
        "      - uses: %s" % SETUP_PYTHON,
        "        with:",
        '          python-version: "%s"' % python,
        "      - uses: %s" % copies.action_ref(params, "tests"),
        "        with:",
        '          pytest-version: "%s"' % pytest,
        "",
        "  guardrails:",
        "    needs: tests",
        "    if: ${{ always() }}",
    ]
    result = [
        "      - name: Project tests passed",
        "        if: ${{ needs.tests.result != 'success' }}",
        "        run: exit 1",
    ]
    workflow = workflow.replace("  guardrails:", "\n".join(job), 1)
    # after the last step, before the commented-out ones, so that every other check still reports
    lines = workflow.rstrip("\n").split("\n")
    end = next((i for i, line in enumerate(lines) if line.strip().startswith("# deps:")), len(lines))
    return "\n".join(lines[:end] + result + lines[end:]) + "\n"
