#!/usr/bin/env python3
"""Install, verify and update factory assets in a target repository.

    factory.py install --tool claude-code --target ../repo \
        --factory-repo my-org/soc-software-factory --sha <40-hex commit>
    factory.py verify  --target ../repo
    factory.py update  --target ../repo [--sha <new commit>]
    factory.py init    --target ../repo --harness codex [--commit|--push --assisted none]
    factory.py doctor  --target ../repo [--repo OWNER/NAME]
    factory.py sync    --target ../repo
    factory.py github-setup --repo OWNER/NAME [--apply]

Design: no telemetry, no hidden network access (docs/adr/0001). Files are copied or
rendered into the target so the change is reviewable as a normal diff. Existing files
are never overwritten: a conflicting file is left alone and the new version is written
next to it as <file>.factory-new. The lock file .factory/lock.json records the installed
version, the parameters, and the SHA-256 of every installed file, so `verify` detects
local changes and `update` only overwrites files that were not modified.
"""

import argparse
import contextlib
import copy
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
PACKAGED = (HERE / "data" / "VERSION").is_file()  # installed as `soc-factory`, not run from a clone
ROOT = HERE / "data" if PACKAGED else HERE.parent
LOCK_PATH = ".factory/lock.json"
WORKFLOW_PATH = ".github/workflows/guardrails.yml"
CLAUDE_SETTINGS = ".claude/settings.json"
CLAUDE_GUARD = ".claude/hooks/guard.py"
COPILOT_GUARD = ".github/hooks/guard.py"
COPILOT_HOOKS = ".github/hooks/factory-guard.json"
LOCK_SCHEMA = 1  # raise when a lock file can no longer be understood by older commands
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(-dev)?$")
TOOLS = ("claude-code", "codex", "copilot", "genie-code")
SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # SHA-1 or SHA-256 object ids
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ORG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
OWNER_RE = re.compile(r"^@[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$")
PACKAGE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
TARGET_RE = re.compile(r"^py3\d{1,2}$")
PROFILES = {"python": {"dir": "assets/profiles/python", "protect": "ruff.toml Makefile"}}
RUFF_VERSION = "0.17.7"  # pinned; bump with a reviewed change
PYTEST_VERSION = "9.2.0"  # pinned; bump with a reviewed change
OLD_PYTEST_VERSION = "8.4.2"  # the last to support Python 3.9
SETUP_PYTHON = "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0"
PYTHON_RE = re.compile(r"^3\.\d{1,2}(\.\d{1,3})?$")
RULESET_PATH = "guardrails/github/rulesets/default-branch.json"
LEVELS = ("standard", "starter")
TARGET_HELP = "repository to work on (default: the git repository you are in)"
SKILL_DIRS = {"claude-code": ".claude/skills", "codex": ".agents/skills", "copilot": ".github/skills"}
NO_TESTS_HELP = "do not run the project's Python tests in CI, and remember it"
WITHOUT_HELP = "do not install this skill or sub-agent, and remember it (repeatable)"
RENAMED = {"factory": "soc-factory"}  # assets that changed name: an opt-out under the old one still holds
STARTER_ACTIONS = ("secrets", "unicode", "trailers")  # what the starter level runs
VENDOR_ACTIONS = "./.github/factory/actions"  # actions copied into the target with --vendor
VENDOR_SCRIPTS = ".github/scripts"  # where the copied actions find ../../../scripts/<name>
STARTER_SCRIPTS = ("check_unicode.py", "check_trailers.py")
ALL_SCRIPTS = (*STARTER_SCRIPTS, "check_protected_tests.py")
TEST_SCRIPT = "run_tests.py"  # copied only when CI runs the project's tests


class FactoryError(Exception):
    """A user-facing error: bad arguments, refused destination, or an unreadable lock file."""


def digest(text):
    """SHA-256 hex digest of a string, as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_digest(path):
    """SHA-256 hex digest of a file's exact bytes (no newline translation, no decoding)."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_dest(target, rel):
    """Refuse a destination that is, or sits under, a symlink, or that escapes the target.

    Installing into a freshly cloned repository must never write through a link the
    repository's author planted (dangling links included).
    """
    path = target
    parts = Path(rel).parts
    for index, part in enumerate(parts, 1):
        path = path / part
        if os.path.islink(path):
            raise FactoryError("refusing to write through symlink: %s" % rel)
        if index < len(parts) and os.path.exists(path) and not os.path.isdir(path):
            raise FactoryError("cannot create %s: %s is not a directory" % (rel, part))
        if index == len(parts) and os.path.isdir(path):
            raise FactoryError("cannot write %s: it is a directory" % rel)
    root = os.path.realpath(target)
    if os.path.commonpath([os.path.realpath(path), root]) != root:
        raise FactoryError("destination escapes the target: %s" % rel)


def read_source(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


def source_ref():
    """Commit the factory files come from, or 'unknown' (e.g. an unpacked archive).

    A packaged command reads the commit recorded at build time: it never asks git about the
    directory it happens to be installed in.
    """
    if PACKAGED:
        recorded = ROOT / "COMMIT"
        if recorded.is_file():
            return recorded.read_text(encoding="utf-8").strip()
        return install_record()[1] or "unknown"  # a git install: the installer recorded the commit
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


# the host must be github.com itself: the start of the address, after a scheme and after a user name
REMOTE_RE = re.compile(
    r"^(?:(?:git\+)?(?:https|http|ssh|git)://)?(?:[^/@]+@)?(?:www\.|ssh\.)?github\.com[:/]"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*?)(?:\.git)?/?$"
)


def install_record():
    """(URL, commit) the installer recorded for the packaged command (PEP 610); ("", "") when unknown.

    The commit is only recorded for an install from git, not for one from a directory or a wheel.
    """
    from importlib import metadata

    try:
        raw = metadata.distribution("soc-software-factory").read_text("direct_url.json")
        data = json.loads(raw)
        return str(data["url"]), str(data.get("vcs_info", {}).get("commit_id", ""))
    except (metadata.PackageNotFoundError, AttributeError, TypeError, ValueError, KeyError):
        return "", ""


def default_factory_repo():
    """OWNER/NAME of the factory: the checkout's `origin`, or where the command was installed from."""
    if PACKAGED:
        url = install_record()[0]
    else:
        try:
            url = subprocess.run(
                ["git", "-C", str(ROOT), "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    match = REMOTE_RE.search(url)
    return "%s/%s" % match.groups() if match else None


def validate(params):
    check_without_type(params.get("without") or [])
    if params["tool"] not in TOOLS:
        raise FactoryError("unknown tool %r (choose from %s)" % (params["tool"], ", ".join(TOOLS)))
    if params.get("level", "standard") not in LEVELS:
        raise FactoryError("--level must be one of %s" % ", ".join(LEVELS))
    if params.get("level") == "starter" and params.get("profile"):
        raise FactoryError("--level starter does not use a language profile")
    if params.get("vendor") and params.get("no_ci"):
        raise FactoryError("--vendor copies the CI actions: it cannot be combined with --no-ci")
    if not params.get("no_ci") and not params.get("vendor"):
        if (
            not params.get("factory_repo")
            or not REPO_RE.fullmatch(params["factory_repo"])
            or ".." in params["factory_repo"].split("/")
        ):
            raise FactoryError("--factory-repo OWNER/NAME is required (or pass --no-ci)")
        if not params.get("sha") or not SHA_RE.fullmatch(params["sha"]):
            raise FactoryError("--sha must be a full commit SHA (40 or 64 hex), never a branch or tag")
    profile = params.get("profile")
    if profile and profile not in PROFILES:
        raise FactoryError("unknown profile %r (choose from %s)" % (profile, ", ".join(PROFILES)))
    if params.get("scaffold"):
        if not profile:
            raise FactoryError("--scaffold needs --profile")
        if not PACKAGE_RE.fullmatch(params["scaffold"]):
            raise FactoryError("--scaffold must be a Python package name (lowercase letters, digits, _)")
    if params.get("test_python") and not PYTHON_RE.fullmatch(str(params["test_python"])):
        raise FactoryError("`test_python` in the lock file must be a Python version such as 3.11")
    if profile and not TARGET_RE.fullmatch(params.get("python_target") or "py311"):
        raise FactoryError("--python-target must look like py311")
    if params.get("codeowners_org") and not ORG_RE.fullmatch(params["codeowners_org"]):
        raise FactoryError("invalid --with-codeowners organisation name")
    if params.get("codeowner") and not OWNER_RE.fullmatch(params["codeowner"]):
        raise FactoryError("--codeowner must look like @user or @org/team")
    if params.get("codeowner") and params.get("codeowners_org"):
        raise FactoryError("--codeowner and --with-codeowners are mutually exclusive")


def lint_exclude(params):
    """ruff setting that skips the files the factory copies: its own CI lints them."""
    skipped = []
    guard = {"claude-code": CLAUDE_GUARD, "copilot": COPILOT_GUARD}.get(params["tool"])
    if guard:
        skipped.append(guard)
    if params.get("vendor"):
        scripts = ALL_SCRIPTS + ((TEST_SCRIPT,) if params.get("tests") else ())
        skipped += ["%s/%s" % (VENDOR_SCRIPTS, name) for name in scripts]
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
    base = ROOT / PROFILES[params["profile"]]["dir"]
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


def action_ref(params, name):
    """`uses:` value of a factory action: the copy in the target, or the pinned factory repository."""
    if params.get("vendor"):
        return "%s/%s" % (VENDOR_ACTIONS, name)
    return "%s/.github/actions/%s@%s" % (params["factory_repo"], name, params["sha"])


def finish_workflow(text, params):
    """Replace the template markers with the profile's steps, or drop them."""
    profile = params.get("profile")
    starter = params.get("level") == "starter"
    out = []
    for line in text.split("\n"):
        marker = line.strip()
        if starter and marker.startswith("# deps: disabled"):
            break  # starter level: nothing after the three checks (deps and sast notes included)
        if starter and re.match(r"(security-events|actions|pull-requests): ", marker):
            continue  # permissions only the deps and sast steps need
        if starter and marker.startswith("- uses:"):
            match = re.search(r"/actions/([a-z-]+)(?:@|$)", line)
            if match and match.group(1) not in STARTER_ACTIONS and match.group(1) != "checkout":
                continue  # starter level: no protected-tests (it needs CODEOWNERS)
        if marker == "# {{PROTECT}}":
            if profile:
                out += ["        with:", '          protect: "%s"' % PROFILES[profile]["protect"]]
        elif marker == "# {{PROFILE_STEPS}}":
            if profile:
                out += [
                    "      - uses: %s" % action_ref(params, "lint-python"),
                    "        with:",
                    "          scope: %s" % ("all" if params.get("scaffold") else "changed"),
                    '          ruff-version: "%s"' % RUFF_VERSION,
                ]
        else:
            out.append(line)
    return "\n".join(out)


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
        "      - uses: %s" % action_ref(params, "tests"),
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


def installed_skills():
    """Skills copied into every target repository: each folder of assets/skills with a SKILL.md."""
    found = (path.parent.name for path in (ROOT / "assets/skills").glob("*/SKILL.md"))
    return sorted(found)


def installed_agents():
    """Sub-agents copied for Claude Code and Copilot: each file of assets/agents but its README."""
    return sorted(path.name for path in (ROOT / "assets/agents").glob("*.md") if path.name != "README.md")


def asset_names():
    """What `--without` accepts: the skills and sub-agents the installer ships."""
    return sorted(set(installed_skills()) | {name[: -len(".md")] for name in installed_agents()})


def check_without(names):
    unknown = sorted(set(names) - set(asset_names()))
    if unknown:
        raise FactoryError(
            "--without %s: not a skill or sub-agent of the factory (choose from %s)"
            % (clean(", ".join(unknown)), ", ".join(asset_names()))
        )


def check_without_type(names):
    if not isinstance(names, (list, tuple)) or not all(isinstance(name, str) for name in names):
        raise FactoryError("`without` in the lock file must be a list of names")


def is_asset(rel):
    """A skill or a sub-agent: the only files `update` removes once they are no longer rendered."""
    if rel.startswith(".claude/agents/"):
        return rel.count("/") == 2 and rel.endswith(".md")
    if rel.startswith(".github/agents/"):
        return rel.count("/") == 2 and rel.endswith(".agent.md")
    return rel.endswith("/SKILL.md") and any(rel.startswith(d + "/") for d in SKILL_DIRS.values())


def render(params):
    """Return {relative path: content} for the given parameters."""
    validate(params)
    tool = params["tool"]
    without = {RENAMED.get(name, name) for name in params.get("without") or []}
    if params.get("profile") == "python":
        commands = (
            "```bash\nmake check    # ruff lint, format check, unit tests\n"
            "make format   # apply ruff fixes and formatting\n```"
        )
    else:
        commands = "<!-- TODO: build, test and lint commands of this repository -->"
    agents = read_source("assets/templates/AGENTS.md.template")
    files = {
        "AGENTS.md": agents.replace("{{TOOL}}", tool).replace("{{COMMANDS}}", commands),
        ".github/pull_request_template.md": read_source("assets/templates/pull_request_template.md"),
    }
    if params.get("profile"):
        files.update(profile_files(params))
    if tool == "claude-code":
        files["CLAUDE.md"] = "@AGENTS.md\n"
        files.update(claude_files(params))
        for name in installed_agents():
            if name[: -len(".md")] in without:
                continue
            files[".claude/agents/" + name] = read_source("assets/agents/" + name)
    elif tool == "copilot":
        files[".github/copilot-instructions.md"] = "Read and follow AGENTS.md at the repository root.\n"
        files[COPILOT_HOOKS] = read_source("harnesses/copilot/hooks.json")
        files[COPILOT_GUARD] = read_source("guardrails/agents/guard.py")
        for name in installed_agents():
            stem = name[: -len(".md")]
            if stem not in without:  # Copilot accepts the tool names Claude Code uses
                files[".github/agents/%s.agent.md" % stem] = read_source("assets/agents/" + name)
    if tool in SKILL_DIRS:  # Genie Code does not load skills from a repository
        for skill in installed_skills():
            if skill in without:
                continue
            files["%s/%s/SKILL.md" % (SKILL_DIRS[tool], skill)] = read_source(
                "assets/skills/%s/SKILL.md" % skill
            )
    if not params.get("no_ci"):
        workflow = read_source("guardrails/github/templates/guardrails.yml")
        workflow = "\n".join(
            line
            for line in workflow.split("\n")
            if not line.startswith("# Copy to") and not line.startswith("# Replace OWNER")
        )
        where = (
            "The factory actions are copied under .github/factory/ and .github/scripts/;\n"
            "# the third-party actions they call are pinned to commits too.\n"
            if params.get("vendor")
            else "The factory actions are pinned to a commit SHA;\n"
            "# the third-party actions they call are those the factory had at that commit.\n"
        )
        workflow = ("# Installed by soc-software-factory (scripts/factory.py). " + where) + workflow.lstrip(
            "\n"
        )
        workflow = re.sub(
            r"OWNER/soc-software-factory/\.github/actions/([a-z-]+)@<SHA>",
            lambda m: action_ref(params, m.group(1)),
            workflow,
        )
        files[WORKFLOW_PATH] = finish_workflow(workflow, params)
        if params.get("tests"):
            files[WORKFLOW_PATH] = add_tests_job(files[WORKFLOW_PATH], params)
        if params.get("vendor"):
            files.update(vendor_files(params))
    if params.get("codeowners_org") or params.get("codeowner"):
        files[".github/CODEOWNERS"] = codeowners_text(params, tool)
    return files


def claude_files(params):
    """The Claude Code settings of the repository and the command guard they register."""
    settings = json.loads(read_source("harnesses/claude-code/settings.json"))
    if params.get("profile") == "python":
        settings["sandbox"]["network"]["allowedDomains"] += ["pypi.org", "files.pythonhosted.org"]
    return {
        CLAUDE_SETTINGS: json.dumps(settings, indent=2) + "\n",
        CLAUDE_GUARD: read_source("guardrails/agents/guard.py"),
    }


def guard_registered(target):
    """True when the repository's Claude Code settings run the command guard before Bash."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
        return any(
            # no matcher and "*" both mean every tool
            {"Bash", "*", ""} & set((entry.get("matcher") or "").split("|"))
            and any(CLAUDE_GUARD in h.get("command", "") for h in entry["hooks"])
            for entry in data["hooks"]["PreToolUse"]
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


# one call of each kind the guard looks at besides Bash
GUARDED_TOOLS = ("PowerShell", "Edit", "Write", "NotebookEdit", "mcp__github__merge_pull_request")


def matcher_covers(matcher, tool):
    """Whether a hook `matcher` selects `tool`, as Claude Code reads it."""
    if matcher in ("", "*"):
        return True
    if re.fullmatch(r"[\w\- ,|]+", matcher):  # a list of exact names
        return tool in [name.strip() for name in re.split(r"[|,]", matcher)]
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


def guard_unseen(target):
    """The tools the repository's Claude Code settings do not run the command guard before."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
        matchers = [
            entry.get("matcher") or ""
            for entry in data["hooks"]["PreToolUse"]
            if any(CLAUDE_GUARD in h.get("command", "") for h in entry["hooks"])
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []  # `guard_registered` already says so
    return [tool for tool in GUARDED_TOOLS if not any(matcher_covers(m, tool) for m in matchers)]


def guard_unseen_message(tools):
    """What `doctor` and `sync` say when the guard is registered for Bash only, or not for all it reads."""
    names = ", ".join("MCP tools" if tool.startswith("mcp__") else tool for tool in tools)
    return (
        "%s: the guard does not run before %s" % (CLAUDE_SETTINGS, names),
        "copy the matchers of the factory's hooks entries (harnesses/claude-code/settings.json)",
    )


# repository settings Copilot reads: `disableAllHooks` in any of them skips the guard
COPILOT_SWITCH_FILES = (
    ".github/copilot/settings.json",
    ".github/copilot/settings.local.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
)


def hooks_switched_off(target):
    """What `doctor` and `sync` say about each settings file that skips the hooks, or may: (problem, fix)."""
    found = []
    for rel in COPILOT_SWITCH_FILES:
        path = target / rel
        if not os.path.lexists(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            found.append(("%s cannot be read: it may switch the hooks off" % rel, "make it valid JSON"))
            continue
        if data.get("disableAllHooks", False) is not False:
            found.append(("%s sets disableAllHooks: the command guard does not run" % rel, "remove that key"))
    return found


def guard_missing_message():
    """What `doctor` and `sync` say when the settings do not run the guard: (problem, what to do)."""
    return (
        "%s does not run the command guard" % CLAUDE_SETTINGS,
        "add the factory's hooks entry to it (harnesses/claude-code/settings.json)",
    )


def settings_gaps(target, shipped):
    """Which protections of the shipped Claude Code settings the repository's file lacks."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    gaps = []
    try:
        if data["sandbox"]["enabled"] is not True:
            gaps.append("the sandbox")
    except (KeyError, TypeError):
        gaps.append("the sandbox")
    try:
        denied = set(data["permissions"]["deny"])
    except (KeyError, TypeError):
        denied = set()
    if not set(json.loads(shipped)["permissions"]["deny"]) <= denied:
        gaps.append("denied secret files")
    return gaps


def settings_gaps_message(gaps):
    """What `doctor` and `sync` say about those gaps: (problem, what to do)."""
    return (
        "%s lacks %s" % (CLAUDE_SETTINGS, " and ".join(gaps)),
        'merge the factory\'s "permissions" and "sandbox" entries into it '
        "(harnesses/claude-code/settings.json)",
    )


def vendor_files(params):
    """Copies of the CI actions and of the scripts they call, for --vendor."""
    starter = params.get("level") == "starter"
    names = STARTER_ACTIONS if starter else sorted(p.name for p in (ROOT / ".github/actions").iterdir())
    names = [name for name in names if name != "tests"] + (["tests"] if params.get("tests") else [])
    files = {}
    for name in names:
        files["%s/%s/action.yml" % (VENDOR_ACTIONS[2:], name)] = read_source(
            ".github/actions/%s/action.yml" % name
        )
    scripts = STARTER_SCRIPTS if starter else ALL_SCRIPTS
    scripts += (TEST_SCRIPT,) if params.get("tests") else ()
    for script in scripts:
        files["%s/%s" % (VENDOR_SCRIPTS, script)] = read_source("scripts/%s" % script)
    return files


def codeowners_text(params, tool):
    """CODEOWNERS from the template: teams under an org, or a single owner for every rule.

    Lines for the tool adapter and for the profile's protected files are added only when
    those files are installed, so the rule 4 check finds a specific owner for each of them.
    """
    text = read_source("guardrails/github/codeowners/CODEOWNERS.template")
    lines = [line for line in text.split("\n") if not line.startswith(("/CLAUDE.md", "**/CLAUDE.md"))]
    guard = "@ORG/security-owners"
    extra = []
    if tool == "claude-code":
        extra.extend((path, guard) for path in ("/CLAUDE.md", "**/CLAUDE.md", "/.claude/", "**/.claude/"))
    elif tool == "codex":
        extra.extend((path, guard) for path in ("/.agents/", "**/.agents/"))
    elif tool == "copilot":  # Copilot also reads .claude/settings*.json, which can switch its hooks off
        extra.extend((path, guard) for path in ("/.claude/", "**/.claude/"))
    if params.get("profile"):
        extra.extend(("/" + name, guard) for name in PROFILES[params["profile"]]["protect"].split())
    for path, owner in extra:
        lines.insert(len(lines) - 1 if lines and not lines[-1] else len(lines), "%-23s %s" % (path, owner))
    text = "\n".join(lines)
    if params.get("codeowner"):
        for team in ("code-owners", "test-owners", "security-owners"):
            text = text.replace("@ORG/" + team, params["codeowner"])
        text = text.replace(
            "Replace the placeholders with real teams (never individual accounts only).",
            "Single owner for every rule: fine for a test repository, not for real use.",
        )
        return text
    return text.replace("@ORG/", "@%s/" % params["codeowners_org"])


def is_check_file(rel):
    """True for the installed files that are controls: the workflow, the copied checks, the command guard."""
    return rel in (WORKFLOW_PATH, CLAUDE_GUARD, COPILOT_GUARD, COPILOT_HOOKS) or rel.startswith(
        (".github/factory/", VENDOR_SCRIPTS + "/")
    )


def significant_lines(text):
    """Workflow lines that matter: no blank or comment-only lines, any CodeQL `languages` value."""
    lines = []
    for line in re.split(r"\r\n|\r|\n", text):  # YAML's line breaks; splitlines() knows more
        line = line.rstrip(" \t")  # YAML's white space; other blanks are content
        if not line or line.lstrip(" \t").startswith("#"):
            continue
        lines.append(re.sub(r"^(\s*languages:)\s*[A-Za-z, -]+?(\s+#.*)?$", r"\1 *", line))
    return lines


def enable_step(text, name):
    """The shipped workflow with its commented-out `deps` or `sast` step switched on."""
    out, inside = [], False
    for line in text.split("\n"):
        body = line.lstrip()
        if body.startswith("# - uses:") and re.search(r"/%s(@|$)" % name, body):
            inside = True
        elif inside and not body.startswith("#   "):
            inside = False
        out.append(line.replace("# ", "", 1) if inside else line)
    return "\n".join(out)


def workflow_state(found, shipped):
    """Compare a workflow with the shipped one: "same", "optional-trailers" or "different".

    "same" allows what the shipped file invites: switching on the deps and sast steps. Turning
    `require` off for the trailers is documented too, but it weakens rule 8, so it is named apart.
    """
    variants = [shipped]
    for name in ("deps", "sast"):
        variants += [enable_step(text, name) for text in variants]
    lines = significant_lines(found)
    if any(lines == significant_lines(text) for text in variants):
        return "same"
    relaxed = [text.replace('require: "true"', 'require: "false"') for text in variants]
    if any(lines == significant_lines(text) for text in relaxed):
        return "optional-trailers"
    return "different"


def check_file_state(path, rel, shipped):
    """State of one check file on disk, against the content this factory ships."""
    linked = any(os.path.islink(p) for p in (path, *list(path.parents)[: len(Path(rel).parts) - 1]))
    if linked or not path.is_file():
        return "different"
    found = path.read_bytes().replace(b"\r\n", b"\n")
    if found == shipped.encode("utf-8"):
        return "same"
    if rel == WORKFLOW_PATH:
        return workflow_state(found.decode("utf-8", "replace"), shipped)
    return "different"


def load_lock(target):
    """Read and validate the lock file; None when absent, FactoryError when malformed."""
    path = target / LOCK_PATH
    if os.path.islink(path):
        raise FactoryError("lock file is a symlink: %s" % LOCK_PATH)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        files, params = data["files"], data["params"]
        data["factory_version"], data["source_ref"], params["tool"]
        schema = int(data.get("schema", LOCK_SCHEMA))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise FactoryError("malformed lock file %s (%s)" % (LOCK_PATH, exc)) from exc
    if schema > LOCK_SCHEMA:
        raise FactoryError(
            "this repository was installed by a newer factory (lock schema %d): upgrade the command" % schema
        )
    if not isinstance(files, dict) or not isinstance(params, dict):
        raise FactoryError("malformed lock file %s" % LOCK_PATH)
    for rel in files:
        parts = Path(rel).parts
        if os.path.isabs(rel) or not parts or ".." in parts or "." in parts:
            raise FactoryError("lock file lists an unsafe path: %r" % rel)
    return data


def version_key(text):
    """Sortable form of a factory version; a -dev version comes before its release."""
    match = VERSION_RE.fullmatch(str(text))
    if not match:
        raise FactoryError("unreadable factory version %r" % clean(text))
    return tuple(int(part) for part in match.groups()[:3]) + (0 if match.group(4) else 1,)


def save_lock(target, params, locked):
    check_dest(target, LOCK_PATH)
    data = {
        "schema": LOCK_SCHEMA,
        "factory_version": read_source("VERSION").strip(),
        "source_ref": source_ref(),
        "params": params,
        "files": locked,
    }
    write(target, LOCK_PATH, json.dumps(data, indent=2, sort_keys=True) + "\n", False)


def write(target, rel, content, dry_run):
    if dry_run:
        return
    check_dest(target, rel)
    path = target / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = os.stat(path).st_mode & 0o777 if os.path.lexists(path) else 0o644
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".factory-tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.encode("utf-8"))
        os.chmod(tmp, mode)
        os.replace(tmp, str(path))  # replaces the directory entry: never writes through a hard link
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def sync(target, files, locked, dry_run, log, restore=False):
    """Apply rendered files to the target.

    Args:
        target: target directory (Path).
        files: {relative path: new content}.
        locked: {relative path: digest} currently recorded in the lock file.
        dry_run: log only, write nothing.
        log: callable receiving one line per action.
        restore: recreate locked files that were deleted (otherwise they are reported).

    Returns:
        (new locked map, number of files needing attention). Existing files are never
        overwritten unless they are unmodified since the last install.
    """
    conflicts = 0
    new_locked = dict(locked)
    for rel in files:  # validate every destination before the first write: no half installs
        check_dest(target, rel)
        check_dest(target, rel + ".factory-new")
    check_dest(target, LOCK_PATH)
    for rel, content in sorted(files.items()):
        path = target / rel
        wanted = digest(content)
        if not os.path.lexists(path):
            if rel in locked and not restore:
                conflicts += 1
                log("missing  %s (deleted since install; use --restore to recreate)" % rel)
                continue
            log("create   %s" % rel)
            write(target, rel, content, dry_run)
            new_locked[rel] = wanted
            continue
        disk = file_digest(path)
        if rel not in locked:
            if disk == wanted:
                log("adopt    %s (identical)" % rel)
                new_locked[rel] = wanted
            else:
                conflicts += 1
                log("conflict %s exists and differs; new version in %s.factory-new" % (rel, rel))
                write(target, rel + ".factory-new", content, dry_run)
        elif wanted == locked[rel]:
            log("ok       %s%s" % (rel, "" if disk == wanted else " (local edits kept, template unchanged)"))
        elif disk == locked[rel]:
            log("update   %s" % rel)
            write(target, rel, content, dry_run)
            new_locked[rel] = wanted
        elif disk == wanted:
            log("adopt    %s (local edit equals new version)" % rel)
            new_locked[rel] = wanted
        else:
            conflicts += 1
            log("conflict %s modified locally; new version in %s.factory-new" % (rel, rel))
            write(target, rel + ".factory-new", content, dry_run)
    return new_locked, conflicts


def retire(target, files, locked, dry_run, log):
    """Remove the skills and sub-agents that are no longer rendered, unless someone edited them.

    Args:
        target: target directory (Path).
        files: {relative path: content} rendered now.
        locked: {relative path: digest} of the lock file; retired assets are dropped from it.
        dry_run: log only, delete nothing.
        log: callable receiving one line per action.
    """
    for rel in sorted(locked):
        if rel in files or not is_asset(rel):
            continue
        path = target / rel
        if not os.path.lexists(path):
            log("forget   %s (no longer installed, already deleted)" % clean(rel))
        else:
            try:
                check_dest(target, rel)  # never delete through a link
                untouched = file_digest(path) == locked[rel]
            except (FactoryError, OSError):
                untouched = False
            if untouched:
                log("remove   %s (no longer installed)" % clean(rel))
                if not dry_run:
                    path.unlink()
                    with contextlib.suppress(OSError):  # the folder stays if it holds anything else
                        path.parent.rmdir()
            else:
                log("kept     %s (edited: yours now; delete it if you do not want it)" % clean(rel))
        del locked[rel]


def workflow_text(target, files, locked, dry_run):
    """The workflow as this update leaves it: on disk, or in a dry run the one it would write."""
    if dry_run and WORKFLOW_PATH in files and locked.get(WORKFLOW_PATH) == digest(files[WORKFLOW_PATH]):
        return files[WORKFLOW_PATH]
    path = target / WORKFLOW_PATH
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def retire_test_files(target, files, locked, dry_run, log):
    """Remove the unmodified runner and action once tests are turned off: lint would no longer skip them."""
    if "/actions/tests" in workflow_text(
        target, files, locked, dry_run
    ):  # deleting them would break the job that calls them
        log(
            "your workflow still runs the tests: merge %s.factory-new by hand, then update again"
            % WORKFLOW_PATH
        )
        return
    for rel in ("%s/%s" % (VENDOR_SCRIPTS, TEST_SCRIPT), VENDOR_ACTIONS[2:] + "/tests/action.yml"):
        path = target / rel
        if rel in files or rel not in locked or os.path.islink(path) or not path.is_file():
            continue
        if file_digest(path) != locked[rel]:
            log("kept (you changed it): %s" % rel)
            continue
        log("remove %s" % rel)
        del locked[rel]
        if not dry_run:
            path.unlink()


def checkout_warnings(params):
    """Warnings when the pinned SHA does not describe the checkout the files come from."""
    warnings = []
    ref = source_ref()
    if params.get("sha") and ref != "unknown" and params["sha"] != ref:
        warnings.append(
            "warning: --sha differs from this checkout (%s): the files come from the "
            "checkout, the workflow pins your SHA" % ref
        )
    if PACKAGED:
        return warnings
    if params.get("sha") and params["sha"] == ref:
        try:
            remote = subprocess.run(
                ["git", "-C", str(ROOT), "branch", "-r", "--contains", ref],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            if not remote:
                warnings.append(
                    "warning: this commit is on no remote branch: push it, "
                    "or the target's CI cannot fetch the actions"
                )
        except (OSError, subprocess.CalledProcessError):
            pass
    try:
        dirty = subprocess.run(
            ["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout.strip()
        if dirty:
            warnings.append("warning: the factory checkout has uncommitted changes")
    except (OSError, subprocess.CalledProcessError):
        pass
    return warnings


def current_repository():
    """Root of the git repository the command is run in, the default --target."""
    try:
        root = Path(git(".", "rev-parse", "--show-toplevel")).resolve()
    except FactoryError as exc:
        raise FactoryError("no repository to work on: run it in one, or pass --target (%s)" % exc) from None
    # never guessed: the factory (any clone or worktree of it), or a home folder kept under git
    if (root / "scripts/factory.py").is_file() and (root / "assets/templates").is_dir():
        raise FactoryError("this is the factory itself: pass --target <repository>")
    if root == Path.home().resolve():
        raise FactoryError("your home folder is a git repository: pass --target <repository>")
    return root


def target_dir(arg):
    if arg is None:
        return current_repository()
    target = Path(arg).resolve()
    if not target.is_dir():
        raise FactoryError("target %s is not a directory" % target)
    return target


def params_from_args(args, target, log=print):
    """Parameters of an install. The checks are copied unless pinning (or no CI) is asked for."""
    factory_repo, sha = args.factory_repo, args.sha
    vendor = args.vendor or not (args.no_ci or args.pinned_actions or sha or factory_repo)
    if not args.no_ci and not vendor:
        if not factory_repo and (factory_repo := default_factory_repo()):
            log("using --factory-repo %s (where the factory comes from)" % factory_repo)
        if not sha and SHA_RE.fullmatch(source_ref()):
            sha = source_ref()
            log("using --sha %s (the commit of this factory)" % sha)
    if args.no_tests:
        tests = {"no_tests": True}
    elif not args.no_ci and (args.scaffold or has_tests(target)):
        tests = {"tests": True, "test_python": detect_python(target, args.python_target, log)}
    else:
        tests = {}
    return {
        **tests,
        "tool": args.tool,
        "factory_repo": factory_repo,
        "sha": sha,
        "no_ci": args.no_ci,
        "codeowners_org": args.with_codeowners,
        "codeowner": args.codeowner,
        "profile": args.profile,
        "scaffold": args.scaffold,
        "python_target": args.python_target,
        "vendor": vendor,
        "level": args.level,
        **without_params(getattr(args, "without", None)),
    }


def without_params(names, before=()):
    """The `without` parameter: the names opted out before and now; absent when there are none."""
    check_without_type(before)  # before merging: a string would be read letter by letter
    names = [RENAMED.get(name, name) for name in names or []]
    check_without(names)
    every = sorted({RENAMED.get(name, name) for name in before} | set(names))
    return {"without": every} if every else {}


def cmd_install(args, log=print):
    """Install the assets into --target; exit 2 when some files conflict, 1 on error."""
    target = target_dir(args.target)
    if args.target is None:
        log("target: %s" % clean(target))
    if load_lock(target) is not None:
        raise FactoryError("already installed here: use `update`")
    params = params_from_args(args, target, log)
    files = render(params)
    for warning in checkout_warnings(params):
        log(warning)
    locked, conflicts = sync(target, files, {}, args.dry_run, log)
    if not args.dry_run:
        save_lock(target, params, locked)
    return 2 if conflicts else 0


def cmd_update(args, log=print):
    """Re-render with the locked parameters (optionally a new SHA); exit 2 on conflicts."""
    target = target_dir(args.target)
    lock = load_lock(target)
    if lock is None:
        raise FactoryError("no lock file: run `install` first")
    if args.target is None:
        log("target: %s" % clean(target))
    current = read_source("VERSION").strip()
    if version_key(lock["factory_version"]) > version_key(current) and not args.allow_downgrade:
        raise FactoryError(
            "installed by factory %s, this command is %s: upgrade it, or pass --allow-downgrade"
            % (clean(lock["factory_version"]), current)
        )
    params = dict(lock["params"])
    had_tests, python_before = params.get("tests"), params.get("test_python")
    for key, value in (("sha", args.sha), ("factory_repo", args.factory_repo)):
        if value:
            params[key] = value
    params.update(without_params(args.without, params.get("without") or []))
    if args.no_tests:
        params.pop("tests", None)
        params["no_tests"] = True
    elif not (params.get("no_tests") or params.get("tests") or params.get("no_ci")) and has_tests(target):
        if params.get("vendor") or args.sha:
            params["tests"] = True
        else:  # the pinned commit may not have the action
            log("tests/ found: to run them in CI, update with --sha <factory commit with the tests action>")
    if params.get("tests"):
        params["test_python"] = detect_python(target, params.get("python_target"), log)
    files = render(params)
    for warning in checkout_warnings(params):
        log(warning)
    previous = dict(lock["files"])
    for rel in args.keep or []:
        path = target / rel
        if rel not in files or os.path.islink(path) or not path.is_file():
            raise FactoryError("--keep %s: not a file this factory installs, or it is missing" % clean(rel))
        if is_check_file(rel) and check_file_state(path, rel, files[rel]) == "different":
            raise FactoryError("--keep %s: doctor does not accept an edited check" % clean(rel))
        previous[rel] = digest(files[rel])  # your version stands until the factory's file changes
    locked, conflicts = sync(target, files, previous, args.dry_run, log, restore=args.restore)
    retire(target, files, locked, args.dry_run, log)
    if params.get("no_tests"):
        retire_test_files(target, files, locked, args.dry_run, log)
    python = params.get("test_python")
    if had_tests and python_before and python != python_before:
        if 'python-version: "%s"' % python in workflow_text(target, files, locked, args.dry_run):
            log("tests now run on Python %s (was %s)" % (python, python_before))
        else:
            log("tests should run on Python %s: merge %s.factory-new by hand" % (python, WORKFLOW_PATH))
    if params.get("tests") and not had_tests:
        if "needs: tests" in workflow_text(target, files, locked, args.dry_run):
            log("tests/ found: CI now runs them (--no-tests to turn this off)")
        elif not (target / WORKFLOW_PATH).is_file():
            log("tests/ found: run update --restore to recreate %s and run them" % WORKFLOW_PATH)
        else:
            log("tests/ found, but your workflow differs: merge %s.factory-new by hand" % WORKFLOW_PATH)
    if not args.dry_run:
        save_lock(target, params, locked)
    return 2 if conflicts else 0


def cmd_verify(args, log=print):
    """Report missing or locally modified installed files; exit 1 on any drift."""
    target = target_dir(args.target)
    lock = load_lock(target)
    if lock is None:
        raise FactoryError("no lock file: nothing installed")
    drift = 0
    for rel, expected in sorted(lock["files"].items()):
        path = target / rel
        if os.path.islink(path) or not path.is_file():
            drift += 1
            log("missing  %s" % clean(rel))
        elif file_digest(path) != expected:
            drift += 1
            log("modified %s" % clean(rel))
        else:
            log("ok       %s" % clean(rel))
    log("factory %s (source %s)" % (clean(lock["factory_version"]), clean(lock["source_ref"])))
    return 1 if drift else 0


def cmd_upgrade(args, log=print):
    """Reinstall the command with uv, at a commit of the repository it was installed from."""
    url, commit = install_record() if PACKAGED else ("", "")
    if not commit:
        raise FactoryError(
            "`upgrade` works for a command installed from git (uv tool install git+URL@commit); "
            "otherwise update your copy of the factory and reinstall it"
        )
    wanted = args.to
    if not wanted:
        # run beside the package, not under the config of the repository the caller is in
        heads = git(HERE, "ls-remote", "--", url, "HEAD").split()
        wanted = heads[0] if heads else ""
    if not SHA_RE.fullmatch(wanted):
        raise FactoryError("--to must be a full commit SHA, never a branch or tag")
    if wanted == commit:
        log("already at %s" % commit)
        return 0
    secret = holds_secret(url)  # never print credentials held in the URL, nor let uv print them
    shown = "<address with a credential>" if secret else url
    log("%s -> %s: uv tool install --force git+%s@%s" % (commit, wanted, shown, wanted))
    if args.dry_run:
        return 0
    try:
        proc = subprocess.run(
            ["uv", "tool", "install", "--force", "git+%s@%s" % (url, wanted)],
            **({"capture_output": True, "text": True} if secret else {}),
        )
    except FileNotFoundError:
        raise FactoryError("uv is not installed or not on PATH") from None
    if proc.returncode != 0:
        hidden = " (its output is not shown: the address holds a credential)" if secret else ""
        raise FactoryError("uv tool install failed" + hidden)
    log("upgraded; run `soc-factory update --target <repository>` to bring a repository up to date")
    return 0


def gh_api(args, body=None):
    """Run `gh api` (JSON body on stdin when given) and return the parsed answer."""
    cmd = ["gh", "api"] + list(args) + (["--input", "-"] if body is not None else [])
    try:
        proc = subprocess.run(
            cmd, input=json.dumps(body) if body is not None else None, capture_output=True, text=True
        )
    except FileNotFoundError:
        raise FactoryError("the GitHub CLI `gh` is not installed or not on PATH") from None
    if proc.returncode != 0:
        raise FactoryError("gh api %s failed: %s" % (" ".join(args), (proc.stderr or proc.stdout).strip()))
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def list_rulesets(repo):
    """Every ruleset of the repository: GitHub returns them one page at a time."""
    found, page = [], 1
    while True:
        batch = gh_api(["repos/%s/rulesets?per_page=100&page=%d" % (repo, page)]) or []
        found += batch
        if len(batch) < 100:
            return found
        page += 1


def covers(wanted, found):
    """True when `found` contains everything in `wanted` (extra keys and list items are fine)."""
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(k in found and covers(v, found[k]) for k, v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(found, list) and all(any(covers(w, f) for f in found) for w in wanted)
    return wanted == found


# GitHub leaves the list out for a caller without write access to the ruleset
HIDDEN_BYPASS = "bypass_actors: not visible to this account: check as an administrator of the repository"
# rule parameters for which True is the looser value
LOOSER_WHEN_TRUE = ("do_not_enforce_on_create",)


def stricter(key, have, want):
    """The stricter of a repository's value and the wanted one for the rule parameter `key`."""
    if key == "allowed_merge_methods":  # a list of what is allowed: fewer is stricter
        return [method for method in have or [] if method in want] or want
    if isinstance(want, bool):
        return bool(have and want) if key in LOOSER_WHEN_TRUE else bool(have or want)
    if isinstance(want, int):
        return max(have, want) if isinstance(have, int) else want
    if isinstance(want, list):  # requirements: keep every one, add the missing ones
        merged = list(have or [])
        for item in want:
            context = item.get("context") if isinstance(item, dict) else None
            at = next((i for i, m in enumerate(merged) if context and m.get("context") == context), None)
            if at is not None:
                merged[at] = {**merged[at], **item}
            elif not any(covers(item, m) for m in merged):
                merged.append(item)
        return merged
    return want


def merge_ruleset(wanted, actual):
    """The ruleset to write over `actual`: what `wanted` asks is added or tightened, nothing is loosened.

    Bypass actors and excluded branches that `wanted` does not list are removed: each is a hole in it.
    """
    if actual.get("target") not in (None, wanted["target"]):
        raise FactoryError(
            "the ruleset %s protects a %s, not a %s: rename it, then run again"
            % (wanted["name"], clean(actual["target"]), wanted["target"])
        )
    conditions = copy.deepcopy(actual.get("conditions") or {})
    ref = conditions.setdefault("ref_name", {})
    include = list(ref.get("include") or [])
    ref["include"] = include + [r for r in wanted["conditions"]["ref_name"]["include"] if r not in include]
    ref["exclude"] = [r for r in ref.get("exclude") or [] if r in wanted["conditions"]["ref_name"]["exclude"]]
    rules = copy.deepcopy(actual.get("rules") or [])
    by_type = {rule["type"]: rule for rule in rules}
    for rule in wanted["rules"]:
        found = by_type.get(rule["type"])
        if found is None:
            rules.append(copy.deepcopy(rule))
        elif rule.get("parameters"):
            parameters = found.setdefault("parameters", {})
            for key, value in rule["parameters"].items():
                parameters[key] = stricter(key, parameters[key], value) if key in parameters else value
    return {
        "name": wanted["name"],
        "target": wanted["target"],
        "enforcement": wanted["enforcement"],
        "conditions": conditions,
        "bypass_actors": [a for a in actual.get("bypass_actors") or [] if a in wanted["bypass_actors"]],
        "rules": rules,
    }


def ruleset_drift(wanted, actual):
    """What `merge_ruleset` would change in the ruleset on GitHub, as readable lines."""
    merged = merge_ruleset(wanted, actual)
    problems = []
    ref = (actual.get("conditions") or {}).get("ref_name") or {}
    conditions = dict(actual.get("conditions") or {})
    conditions["ref_name"] = {**ref, "include": ref.get("include") or [], "exclude": ref.get("exclude") or []}
    found = {
        "name": actual.get("name"),
        "target": actual.get("target"),
        "enforcement": actual.get("enforcement"),
        "conditions": conditions,
        "bypass_actors": actual.get("bypass_actors"),
    }
    for key, value in found.items():
        if key == "bypass_actors" and key not in actual:
            problems.append(HIDDEN_BYPASS)
        elif value != merged[key]:
            problems.append("%s: wanted %r, found %r" % (key, merged[key], actual.get(key)))
    rules = {rule["type"]: rule.get("parameters") or {} for rule in actual.get("rules") or []}
    for rule in merged["rules"]:
        kind = rule["type"]
        if kind not in rules:
            problems.append("rule %s is missing" % kind)
            continue
        for key, value in (rule.get("parameters") or {}).items():
            if rules[kind].get(key) != value:
                problems.append("%s.%s: wanted %r, found %r" % (kind, key, value, rules[kind].get(key)))
    return problems


def origin_repository():
    """OWNER/NAME of `origin` in the current repository, only when it is exactly on github.com.

    The URL is never printed: it can carry a token.
    """
    ask = "no GitHub repository found from `origin` here: pass --repo OWNER/NAME"
    try:
        url = git(Path.cwd(), "remote", "get-url", "origin")
    except FactoryError:
        raise FactoryError(ask) from None
    if "://" in url:
        parts = urlsplit(url)
        host, path = parts.hostname or "", parts.path
    else:  # user@host:owner/name, or a local path
        head, _, path = url.partition(":")
        host = head.rpartition("@")[2] if "/" not in head else ""
    name = path.strip("/")
    name = name[:-4] if name.endswith(".git") else name
    if host.lower() != "github.com" or not REPO_RE.fullmatch(name) or ".." in name.split("/"):
        raise FactoryError(ask)
    return name


@contextlib.contextmanager
def github_com(pinned):
    """With `pinned`, `gh` talks to github.com whatever GH_HOST or its login says."""
    before = os.environ.get("GH_HOST")
    if pinned:
        os.environ["GH_HOST"] = "github.com"
    try:
        yield
    finally:
        if pinned and before is None:
            del os.environ["GH_HOST"]
        elif pinned:
            os.environ["GH_HOST"] = before


def cmd_github_setup(args, log=print):
    """Check the repository ruleset against the factory's; --apply creates or fixes it and reads it back."""
    repo = origin_repository() if args.repo is None else args.repo
    if not REPO_RE.fullmatch(repo):
        raise FactoryError("--repo must look like OWNER/NAME")
    log("repository: %s%s" % (repo, " (from origin)" if args.repo is None else ""))
    with github_com(args.repo is None):
        return setup_ruleset(repo, args.apply, log)


def setup_ruleset(repo, apply, log):
    """Compare the ruleset of `repo` with the factory's and, with `apply`, create it or add to it."""
    wanted = json.loads(read_source(RULESET_PATH))
    base = "repos/%s/rulesets" % repo

    def current():
        for item in list_rulesets(repo):
            if item.get("name") == wanted["name"]:
                return gh_api(["%s/%s" % (base, item["id"])])
        return None

    actual = current()
    if actual is None:
        log("missing  ruleset %s" % wanted["name"])
        if not apply:
            log("run again with --apply to create it")
            return 1
        body = wanted
        gh_api(["-X", "POST", base], body)
    else:
        problems = ruleset_drift(wanted, actual)
        for line in problems:
            log("differs  %s" % clean(line))
        if not problems:
            log("ok       ruleset %s has what the factory wants" % wanted["name"])
            return 0
        if HIDDEN_BYPASS in problems:
            log("nothing written: a change could remove bypass actors without showing them")
            return 1
        if not apply:
            log("run again with --apply to add or tighten these; the rest of the ruleset is kept")
            return 1
        body = merge_ruleset(wanted, actual)
        gh_api(["-X", "PUT", "%s/%s" % (base, actual["id"])], body)
    # Read back: GitHub may accept a body and still drop a field (seen with the web import).
    problems = ruleset_drift(body, current() or {})
    for line in problems:
        log("differs  %s" % clean(line))
    if problems:
        log("GitHub did not keep the wanted settings: fix them by hand in the repository rules")
        return 1
    log("applied  ruleset %s (read back and matching)" % wanted["name"])
    return 0


def holds_secret(word):
    """True for an address that may carry a credential: before the host, or in a query."""
    if re.fullmatch(r"(?:git\+)?ssh://[^/:@?\s]+@[^@?\s]*", word):  # a user name alone, as in ssh://git@host
        return False
    return bool(
        re.match(r"(?:git\+)?[A-Za-z][\w+.-]*://.*[@?]", word, re.S)
        or re.match(r"[^/\s:]+:.*@[\w.-]+:", word, re.S)  # user:password@host:path
    )


def git(target, *args):
    """Run git in the target repository and return its output."""
    try:
        proc = subprocess.run(["git", "-C", str(target), *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise FactoryError("git is not installed or not on PATH") from None
    if proc.returncode != 0:
        if any(holds_secret(a) for a in args):  # no part of it is safe to repeat, git's own message included
            raise FactoryError(
                "git %s failed (the address holds a credential: nothing more is shown)" % args[0]
            )
        message = "git %s failed: %s" % (" ".join(args), (proc.stderr or proc.stdout).strip())
        # an address can hold a token: never print what stands before the host
        message = re.sub(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s]*@", r"\1", message)
        # git can echo an address it read from its own configuration, such as `origin`
        raise FactoryError(re.sub(r"([A-Za-z][\w+.-]*://)[^\n]*[@?][^\n]*", r"\1<hidden>", message))
    return proc.stdout.strip()


ASSISTED_RE = re.compile(r"(none|[a-z][a-z0-9-]*/D[0-2])")


def clean(text):
    """Printable ASCII only: names read from a target repository may carry control characters."""
    return re.sub(r"[^\x20-\x7e]", "?", str(text))


def init_trailers(assisted):
    """Trailer paragraphs of the commits made by init: unassisted, or the agent and its level."""
    if not ASSISTED_RE.fullmatch(assisted):
        raise FactoryError("--assisted must be `none` or <tool>/D0..D2 (installing guardrails is C3)")
    if assisted == "none":
        return ["Factory-Assisted: none"]
    return ["Factory-Assisted: %s" % assisted, "Change-Class: C3"]


def init_preflight(args, target):
    """Refuse before any file is written when the commit or push cannot succeed."""
    if not (target / ".git").exists():
        raise FactoryError("--commit needs a git repository in the target (run `git init`)")
    if args.branch.startswith("-"):
        raise FactoryError("invalid branch name %r" % args.branch)
    git(target, "check-ref-format", "--branch", args.branch)
    if git(target, "diff", "--cached", "--name-only"):
        raise FactoryError("the index holds staged changes: commit or unstage them first")
    try:
        git(target, "rev-parse", "--verify", "refs/heads/%s" % args.branch)
    except FactoryError:
        pass
    else:
        raise FactoryError("branch %s already exists" % args.branch)
    if args.push:
        try:
            git(target, "remote", "get-url", "origin")
        except FactoryError:
            raise FactoryError("--push needs a remote named origin") from None


def cli():
    """How to run this tool again, as a command that can be pasted."""
    if PACKAGED:
        return "soc-factory"
    return "python3 %s" % shlex.quote(str(ROOT / "scripts" / "factory.py"))


def print_commit_steps(args, target, message, log):
    """Print the commands that commit the installed files; return (base branch, whether it must be pushed)."""
    quoted = shlex.quote(args.target)
    has_git = (target / ".git").exists()
    try:
        git(target, "rev-parse", "--verify", "HEAD")
        base, empty = git(target, "rev-parse", "--abbrev-ref", "HEAD"), False
    except FactoryError:
        base, empty = "main", True
    log("review the files, then commit them on a branch:")
    if empty:  # without a base commit, the install would land on the default branch unreviewed
        if not has_git:
            log("     git -C %s init" % quoted)
        log("     git -C %s symbolic-ref HEAD refs/heads/main" % quoted)
        log(
            "     git -C %s commit --allow-empty -m %s -m %s"
            % (quoted, shlex.quote("chore: initial commit"), shlex.quote(message[-1]))
        )
    paths = [LOCK_PATH, *sorted(load_lock(target)["files"])]
    log("     git -C %s checkout -b %s" % (quoted, shlex.quote(args.branch)))
    log("     git -C %s add -- %s" % (quoted, " ".join(shlex.quote(p) for p in paths)))
    log("     git -C %s commit %s" % (quoted, " ".join(shlex.quote(part) for part in message)))
    return base, empty


def interactive():
    """True when a person can answer: a terminal, not CI or a command run by an agent."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask(question, valid):
    """The answer to `question`, asked again until `valid` accepts it."""
    while True:
        try:
            answer = input(question).strip()
        except (EOFError, KeyboardInterrupt):
            raise FactoryError("cancelled: nothing was written") from None
        if valid(answer):
            return answer


def ask_options(args):
    """Ask for the install options that were not given; True when something was asked."""
    asked = False
    if not args.tool:
        args.tool = ask("Coding agent (%s): " % ", ".join(TOOLS), lambda a: a in TOOLS)
        asked = True
    if not args.codeowner and not args.with_codeowners:
        question = "Code owner of the protected files (@user or @org/team, empty for none): "
        args.codeowner = ask(question, lambda a: not a or OWNER_RE.fullmatch(a)) or None
        asked = True
    if args.level is None and args.profile is None:
        question = "Use the recommended settings (standard level, no language profile)? [Y/n] "
        if ask(question, lambda a: a.lower() in ("", "y", "yes", "n", "no")).lower().startswith("n"):
            args.level = ask("Level (%s): " % ", ".join(LEVELS), lambda a: a in LEVELS)
            if args.level == "standard":
                question = "Language profile (%s, empty for none): " % ", ".join(sorted(PROFILES))
                args.profile = ask(question, lambda a: not a or a in PROFILES) or None
        asked = True
    return asked


def cmd_init(args, log=print):
    """Install, then optionally commit on a branch (--commit) and push it with a pull request (--push).

    Raises FactoryError, before writing anything, when the target is not a clean git repository, the branch
    name is invalid or taken, or --push has no origin. In an empty repository, an initial commit creates
    `main` first, and --push publishes that `main` too (else the first branch pushed becomes the default).
    """
    if args.assisted is not None:
        trailers = init_trailers(args.assisted)
    elif args.commit or args.push:
        raise FactoryError(
            "--assisted is required with --commit and --push: `none` if no agent helped, else <tool>/D0..D2"
        )
    else:  # printed commands only: a placeholder the trailer check rejects until it is filled in
        trailers = ["Factory-Assisted: TOOL/Dn"]
    target = target_dir(args.target)
    if args.target is None:
        log("target: %s" % clean(target))
        args.target = str(target)  # the printed commands must work from any folder
    asked = False
    if interactive():
        if load_lock(target) is not None:  # say so before asking anything
            raise FactoryError("already installed here: use `update`")
        asked = ask_options(args)
    if not args.tool:
        build_parser().error("the following arguments are required: --harness/--tool")
    args.level = args.level or "standard"
    commit = (args.commit or args.push) and not args.dry_run
    if commit:
        init_preflight(args, target)
    if asked and not args.dry_run:
        args.dry_run = True
        cmd_install(args, log)
        args.dry_run = False
        if ask("Install these files? [y/N] ", lambda a: True).lower() not in ("y", "yes"):
            log("nothing was written")
            return 1
    rc = cmd_install(args, log)
    if args.dry_run or rc != 0:
        if rc == 2:
            log("conflicts: merge each .factory-new file by hand and delete it, then run")
            log("  %s update --target %s --keep <file>" % (cli(), shlex.quote(args.target)))
            log("for each, and commit. For the workflow and copied checks, take the factory's version")
        return rc
    remote, has_origin = None, False
    if (target / ".git").exists():
        try:
            url = git(target, "remote", "get-url", "origin")
            has_origin = True  # even when the URL is not a github.com one (SSH alias, GitHub Enterprise)
            match = REMOTE_RE.search(url)
            remote = "%s/%s" % match.groups() if match else None
        except FactoryError:
            pass
    repo = remote or "OWNER/NAME"
    # one paragraph for all trailers: git only reads the last one as trailers
    message = ["-m", "chore: install factory guardrails", "-m", "\n".join(trailers)]
    if commit:
        created_base = False
        try:
            git(target, "rev-parse", "--verify", "HEAD")
        except FactoryError:
            git(target, "symbolic-ref", "HEAD", "refs/heads/main")
            git(
                target,
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "chore: initial commit",
                *message[2:],
            )
            created_base = True
        base = git(target, "rev-parse", "--abbrev-ref", "HEAD")
        git(target, "checkout", "-q", "-b", args.branch)
        lock = load_lock(target)
        paths = [LOCK_PATH, *sorted(lock["files"])]
        git(target, "add", "--", *paths)
        git(target, "commit", "-q", *message, "--", *paths)
        push_base = created_base
        log("committed on branch %s (base %s)" % (args.branch, base))
        if args.push:
            # an empty GitHub repository takes the first branch pushed as its default branch
            if created_base or not git(target, "ls-remote", "--heads", "origin"):
                log("pushing %s too: the GitHub repository was empty" % base)
                git(target, "push", "-q", "origin", base)
            git(target, "push", "-q", "-u", "origin", args.branch)
            try:
                proc = subprocess.run(
                    ["gh", "pr", "create", "--fill", "--base", base, "--head", args.branch],
                    cwd=str(target),
                    capture_output=True,
                    text=True,
                )
            except FileNotFoundError:
                raise FactoryError(
                    "branch pushed, but gh is not installed: open the pull request on GitHub"
                ) from None
            if proc.returncode != 0:
                raise FactoryError("branch pushed, but gh pr create failed: %s" % clean(proc.stderr.strip()))
            log(proc.stdout.strip())
    else:
        base, push_base = print_commit_steps(args, target, message, log)
        if args.assisted is None:
            log("     replace TOOL/Dn with none, or with your agent and level (codex/D2) and, on the next")
            log("     line of the same -m, Change-Class: C3")
    log("next:")
    if not args.push:
        quoted = shlex.quote(args.target)
        log("  0. push and open the pull request:")
        if not has_origin:
            log("     git -C %s remote add origin https://github.com/%s.git" % (quoted, repo))
        if push_base:  # first, or the install branch would become the default branch on GitHub
            log("     git -C %s push -u origin %s" % (quoted, shlex.quote(base)))
        else:
            log("     only if the GitHub repository is still empty, push %s first:" % base)
            log("       git -C %s push -u origin %s" % (quoted, shlex.quote(base)))
        log("     git -C %s push -u origin %s" % (quoted, shlex.quote(args.branch)))
        log(
            "     (cd %s && gh pr create --fill --base %s --head %s)"
            % (quoted, shlex.quote(base), shlex.quote(args.branch))
        )
    log("  1. get the pull request reviewed and merged (the guardrails check must be green)")
    lock_params = load_lock(target)["params"]
    owned = lock_params.get("codeowner") or lock_params.get("codeowners_org")
    if lock_params.get("vendor") and not owned:
        log("     the checks are copied under .github/: without CODEOWNERS and the ruleset, a pull request")
        log("     can edit them and pass (add --codeowner @you-or-team when installing)")
    if args.level == "starter":
        log(
            "  2. the starter level needs no ruleset. To enforce the checks later, delete .factory/lock.json,"
        )
        log("     then install at the standard level and merge the .factory-new files (the workflow too)")
        log("  3. see what is missing:")
        log("     %s doctor --target %s" % (cli(), shlex.quote(args.target)))
    else:
        log("  2. create the ruleset that blocks merging:")
        log("     %s github-setup --repo %s --apply" % (cli(), repo))
        log("  3. see what is missing:")
        log("     %s doctor --target %s --repo %s" % (cli(), shlex.quote(args.target), repo))
    if args.tool in SKILL_DIRS and "soc-factory" not in lock_params.get("without", []):
        start = "$soc-factory" if args.tool == "codex" else "/soc-factory"
        log("or open %s in the repository and run %s setup" % (args.tool, start))
    return 0


def local_checks():
    """The module behind `check --staged` and the hook, shipped with the scripts it reuses."""
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import local_check

    return local_check


def own_command():
    """This command as full paths, for a hook that must not depend on the PATH."""
    if PACKAGED:
        return [os.path.abspath(sys.argv[0])]
    return [sys.executable, str(ROOT / "scripts" / "factory.py")]


def cmd_check(args, log=print):
    """Run the fast checks on what is staged; exit 1 on a failure, 2 when a check could not run."""
    if not args.staged:
        raise FactoryError("only `check --staged` is built so far; CI runs the other checks")
    return local_checks().check_staged(args.target, FactoryError, log)


def cmd_sync(args, log=print):
    """Say the next step to bring a repository up to date; change nothing. Exit 0, 1 (a step) or 2."""
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import sync_report

    try:
        return sync_report.report(sys.modules[__name__], args, log)
    except FactoryError as exc:  # exit 1 means "a step is left": what cannot be read is 2
        log("not checked: %s" % clean(exc))
        return 2


def cmd_hook(args, log=print):
    """Install or remove the optional git pre-commit hook of this clone."""
    if args.action == "uninstall":
        return local_checks().uninstall(args.target, FactoryError, log)
    return local_checks().install(args.target, own_command(), FactoryError, log)


def cmd_doctor(args, log=print):
    """Say what is missing or wrong in an installed repository; exit 1 when something must be fixed."""
    if PACKAGED:
        sys.path.insert(0, str(ROOT / "scripts"))
    from check_protected_tests import owners_for, parse_codeowners

    target = target_dir(args.target)
    failures = 0
    ruleset_checked = False

    def report(level, text, hint=None):
        nonlocal failures
        log("%-4s  %s" % (level, clean(text)))  # names come from the target: print them inert
        if hint:
            log("      -> %s" % clean(hint))
        failures += level == "FAIL"

    lock = load_lock(target)
    if lock is None:
        report(
            "FAIL",
            "factory not installed here",
            "run: %s install --harness <tool> --target %s" % (cli(), shlex.quote(str(target))),
        )
        return 1
    params = lock["params"]
    drift = [rel for rel in sorted(lock["files"]) if not (target / rel).is_file()]
    changed = [
        rel
        for rel, digest_ in sorted(lock["files"].items())
        if not is_check_file(rel) and (target / rel).is_file() and file_digest(target / rel) != digest_
    ]
    if drift:
        report(
            "FAIL",
            "installed files are missing: %s" % ", ".join(drift),
            "run: %s update --target %s --restore" % (cli(), shlex.quote(str(target))),
        )
    else:
        report(
            "ok", "%d installed files present (factory %s)" % (len(lock["files"]), lock["factory_version"])
        )
    if changed:
        report("WARN", "locally modified: %s" % ", ".join(changed), "expected if you edited them on purpose")
    try:
        older = version_key(lock["factory_version"]) > version_key(read_source("VERSION").strip())
    except FactoryError:
        older = True
    if older:
        report(
            "FAIL", "installed by a newer or unknown factory version", "upgrade this command, then run again"
        )
    if params.get("no_ci") and any(os.path.lexists(target / n) for n in (WORKFLOW_PATH, ".github/factory")):
        report("FAIL", "%s says no CI, but guardrail files are present" % LOCK_PATH, "review the lock file")
    if not params.get("no_ci") and not params.get("vendor"):
        report(
            "WARN",
            "the workflow calls %s@%s: check that this is your factory"
            % (params.get("factory_repo"), params.get("sha")),
        )
    try:
        shipped = render(params)
    except (FactoryError, KeyError, TypeError, AttributeError, OSError) as exc:
        shipped = {}
        report("FAIL", "cannot rebuild the installed files from %s (%s)" % (LOCK_PATH, exc))
    # against what this command ships, not the lock: a pull request can edit both a check and its digest
    states = {
        rel: check_file_state(target / rel, rel, text) for rel, text in shipped.items() if is_check_file(rel)
    }
    different = sorted(rel for rel, state in states.items() if state == "different")
    if different:
        report(
            "FAIL",
            "checks differ from what this factory ships: %s" % ", ".join(different),
            "run: %s update --target %s; if a file was edited, delete it first and add --restore"
            % (cli(), shlex.quote(str(target))),
        )
    elif states:
        guards = {CLAUDE_GUARD, COPILOT_GUARD, COPILOT_HOOKS}
        what = "command guard matches" if set(states) <= guards else "workflow and checks match"
        report("ok", "%s what this factory ships" % what)
    if CLAUDE_GUARD in shipped and CLAUDE_GUARD in lock["files"] and not guard_registered(target):
        report("FAIL", *guard_missing_message())
    elif CLAUDE_GUARD in shipped and CLAUDE_GUARD in lock["files"] and guard_unseen(target):
        report("WARN", *guard_unseen_message(guard_unseen(target)))
    if params.get("tool") == "copilot":
        for problem, fix in hooks_switched_off(target):
            report("FAIL", problem, fix)
    settings = CLAUDE_SETTINGS  # a deleted file is already reported above
    if settings in shipped and settings in lock["files"] and (target / settings).is_file():
        gaps = settings_gaps(target, shipped[CLAUDE_SETTINGS])
        if gaps:
            problem, fix = settings_gaps_message(gaps)
            if (
                file_digest(target / CLAUDE_SETTINGS) == lock["files"][CLAUDE_SETTINGS]
            ):  # untouched: update it
                fix = "run: %s update --target %s" % (cli(), shlex.quote(str(target)))
            report("FAIL", problem, fix)
    if "optional-trailers" in states.values():
        report("WARN", "the workflow does not require trailers on every commit (rule 8)")
    every = sorted(set(shipped) | set(lock["files"]))
    unmerged = [rel + ".factory-new" for rel in every if os.path.lexists(target / (rel + ".factory-new"))]
    if unmerged:
        report("FAIL", "unresolved conflicts: %s" % ", ".join(unmerged), "merge each by hand, then delete it")
    untracked = sorted(rel for rel in shipped if rel not in lock["files"] and not is_check_file(rel))
    if untracked:
        report(
            "FAIL",
            "never installed by the factory: %s" % ", ".join(untracked),
            "run: %s update --target %s; to keep your own version add --keep PATH"
            % (cli(), shlex.quote(str(target))),
        )
    if not params.get("no_ci") and not params.get("tests"):
        report("WARN", "the project's tests are not run in CI")
    if params.get("no_ci"):
        report("WARN", "installed with --no-ci: nothing runs the guardrails")
    elif not (target / WORKFLOW_PATH).is_file():
        report(
            "FAIL",
            "no .github/workflows/guardrails.yml",
            "run: %s update --target %s --restore" % (cli(), shlex.quote(str(target))),
        )
    todo = (
        (target / "AGENTS.md").read_text(encoding="utf-8", errors="replace")
        if (target / "AGENTS.md").is_file()
        else ""
    )
    if "TODO" in todo:
        report(
            "WARN",
            "AGENTS.md still has TODO sections",
            "complete them (build, test and lint commands, architecture)",
        )
    if params.get("vendor") and params.get("level") == "starter":
        report(
            "WARN",
            "vendored checks live in .github/: a pull request can edit them and pass its own check",
            "use the standard level with CODEOWNERS on /.github/, or install with --pinned-actions",
        )
    if params.get("level") != "starter" and not params.get("no_ci"):
        owners_file = next(
            (
                target / n
                for n in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
                if (target / n).is_file()
            ),
            None,
        )
        if owners_file is None:
            report(
                "FAIL",
                "no CODEOWNERS file",
                "rule 4 needs a specific owner: write .github/CODEOWNERS, "
                "or delete %s and install again with the same options plus --codeowner" % LOCK_PATH,
            )
        else:
            rules = parse_codeowners(owners_file.read_text(encoding="utf-8", errors="replace"))
            paths = ["tests/test_example.py"] + [
                "/" + n for n in PROFILES.get(params.get("profile"), {}).get("protect", "").split()
            ]
            paths += [
                ".github/workflows/guardrails.yml",
                LOCK_PATH,
                owners_file.relative_to(target).as_posix(),
            ]
            if params.get("vendor"):
                paths += [n for n in shipped if is_check_file(n) and n != WORKFLOW_PATH]
            missing = [p.lstrip("/") for p in paths if not owners_for(p.lstrip("/"), rules)]
            if missing:
                report(
                    "FAIL",
                    "no specific CODEOWNERS owner for: %s" % ", ".join(missing),
                    "add a rule for each (a `*` rule does not count)",
                )
            else:
                report("ok", "CODEOWNERS has a specific owner for tests and protected files")
    if (target / ".git").exists() and not local_checks().hook_runs(target):
        report("WARN", "no pre-commit hook run by git in this clone (optional)", "%s hook install" % cli())
    if args.repo:
        if not REPO_RE.fullmatch(args.repo):
            raise FactoryError("--repo must look like OWNER/NAME")
        try:
            wanted = json.loads(read_source(RULESET_PATH))
            found = next(
                (r for r in list_rulesets(args.repo) if r.get("name") == wanted["name"]),
                None,
            )
            if found is None:
                report(
                    "FAIL",
                    "no ruleset %s on %s" % (wanted["name"], args.repo),
                    "run: %s github-setup --repo %s --apply" % (cli(), args.repo),
                )
            else:
                problems = ruleset_drift(wanted, gh_api(["repos/%s/rulesets/%s" % (args.repo, found["id"])]))
                if problems:
                    report(
                        "FAIL",
                        "ruleset differs: %s" % "; ".join(problems),
                        "run: %s github-setup --repo %s --apply" % (cli(), args.repo),
                    )
                else:
                    report("ok", "ruleset %s matches" % wanted["name"])
            ruleset_checked = True
        except FactoryError as exc:
            report(
                "FAIL",
                "could not check the ruleset (%s)" % exc,
                "is gh installed and logged in (gh auth login)?",
            )
    elif params.get("level") != "starter":
        report(
            "WARN", "GitHub ruleset not checked", "add --repo OWNER/NAME (the ruleset is what blocks merging)"
        )
    if failures:
        log("not ready: fix the FAIL lines above")
    elif params.get("level") == "starter" or ruleset_checked:
        log("ready")
    else:
        log("files ready; the GitHub ruleset was not verified, so nothing blocks merging yet")
    return 1 if failures else 0


def add_install_arguments(install, asked=False):
    """Arguments shared by `install` and `init`; with `asked`, those left out stay unset, to be asked for."""
    install.add_argument(
        "--harness",
        "--tool",
        dest="tool",
        required=not asked,
        choices=TOOLS,
        help="coding agent to write the adapter for",
    )
    install.add_argument("--target", help=TARGET_HELP)
    install.add_argument(
        "--factory-repo",
        help="OWNER/NAME of the repository holding the CI actions (default: origin of this checkout)",
    )
    install.add_argument(
        "--sha", help="full commit SHA of the factory repository to pin (default: HEAD of this checkout)"
    )
    install.add_argument("--no-ci", action="store_true", help="skip the guardrails workflow")
    install.add_argument(
        "--with-codeowners",
        metavar="ORG",
        help="also write .github/CODEOWNERS with teams under ORG (teams must exist)",
    )
    install.add_argument(
        "--codeowner",
        metavar="@OWNER",
        help="also write .github/CODEOWNERS with one owner (@user or @org/team) for every rule",
    )
    install.add_argument(
        "--profile", choices=sorted(PROFILES), help="language profile: uniform linter config and commands"
    )
    install.add_argument(
        "--scaffold",
        metavar="PACKAGE",
        help="with --profile: also create the directory layout (new repositories)",
    )
    install.add_argument("--python-target", default="py311", help="Python target for the python profile")
    actions = install.add_mutually_exclusive_group()
    actions.add_argument(
        "--vendor",
        action="store_true",
        help="copy the CI actions and scripts into the target (the default)",
    )
    actions.add_argument(
        "--pinned-actions",
        action="store_true",
        help="call the factory's actions pinned to a commit instead of copying them",
    )
    install.add_argument(
        "--level",
        choices=LEVELS,
        default=None if asked else "standard",
        help="starter = secrets, Unicode, trailers and the tests if any; standard = everything (default)",
    )
    install.add_argument("--without", action="append", metavar="NAME", help=WITHOUT_HELP)
    install.add_argument("--no-tests", action="store_true", help=NO_TESTS_HELP)
    install.add_argument("--dry-run", action="store_true")


def version_line():
    """What `--version` prints: the version and the commit the files come from."""
    return "soc-factory %s (source %s)" % (read_source("VERSION").strip(), source_ref())


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=version_line())
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install", help="install assets into a target repository")
    add_install_arguments(install)
    install.set_defaults(func=cmd_install)

    update = sub.add_parser("update", help="re-render with the locked parameters")
    update.add_argument("--target", help=TARGET_HELP)
    update.add_argument("--factory-repo")
    update.add_argument("--sha", help="new full commit SHA to pin")
    update.add_argument("--dry-run", action="store_true")
    update.add_argument(
        "--allow-downgrade", action="store_true", help="write over files installed by a newer factory"
    )
    update.add_argument("--restore", action="store_true", help="recreate installed files that were deleted")
    update.add_argument("--without", action="append", metavar="NAME", help=WITHOUT_HELP)
    update.add_argument("--no-tests", action="store_true", help=NO_TESTS_HELP)
    update.add_argument(
        "--keep",
        action="append",
        metavar="PATH",
        help="keep your version of this file: no conflict until the factory's version changes (repeatable)",
    )
    update.set_defaults(func=cmd_update)

    upgrade = sub.add_parser("upgrade", help="reinstall this command at a newer commit of the factory")
    upgrade.add_argument("--to", help="full commit SHA (default: head of the factory's default branch)")
    upgrade.add_argument("--dry-run", action="store_true")
    upgrade.set_defaults(func=cmd_upgrade)

    verify = sub.add_parser("verify", help="report missing or locally modified files")
    verify.add_argument("--target", help=TARGET_HELP)
    verify.set_defaults(func=cmd_verify)

    init = sub.add_parser(
        "init", help="install, optionally commit and open the pull request, say what is next"
    )
    add_install_arguments(init, asked=True)
    init.add_argument("--commit", action="store_true", help="commit the installed files on a new branch")
    init.add_argument(
        "--push", action="store_true", help="push the branch and open a pull request (implies --commit)"
    )
    init.add_argument(
        "--assisted",
        metavar="TOOL/Dn",
        help="Factory-Assisted trailer of the commits, required with --commit and --push: "
        "`none` if no agent helped, else e.g. codex/D2",
    )
    init.add_argument("--branch", default="chore/install-factory", help="branch name (default: %(default)s)")
    init.set_defaults(func=cmd_init)

    sync_cmd = sub.add_parser(
        "sync", help="say the next step to bring a repository up to date; changes nothing"
    )
    sync_cmd.add_argument("--target", help=TARGET_HELP)
    sync_cmd.set_defaults(func=cmd_sync)

    check = sub.add_parser("check", help="run the fast checks on what is staged, before a commit")
    check.add_argument("--staged", action="store_true", help="secrets and invisible Unicode in the index")
    check.add_argument("--target", help=TARGET_HELP)
    check.set_defaults(func=cmd_check)

    hook = sub.add_parser("hook", help="install or remove the optional git pre-commit hook of this clone")
    hook.add_argument("action", choices=("install", "uninstall"))
    hook.add_argument("--target", help=TARGET_HELP)
    hook.set_defaults(func=cmd_hook)

    doctor = sub.add_parser("doctor", help="say what is missing in an installed repository")
    doctor.add_argument("--target", help=TARGET_HELP)
    doctor.add_argument("--repo", help="OWNER/NAME on GitHub: also check the ruleset")
    doctor.set_defaults(func=cmd_doctor)

    setup = sub.add_parser("github-setup", help="check or apply the GitHub ruleset of a repository")
    setup.add_argument(
        "--repo", help="OWNER/NAME of the code repository (default: from origin, on github.com)"
    )
    setup.add_argument(
        "--apply",
        action="store_true",
        help="create the ruleset, or add to and tighten it (default: check only)",
    )
    setup.set_defaults(func=cmd_github_setup)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FactoryError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
