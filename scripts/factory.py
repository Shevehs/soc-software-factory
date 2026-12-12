#!/usr/bin/env python3
"""Install, verify and update factory assets in a target repository.

    factory.py install --tool claude-code --target ../repo \
        --factory-repo my-org/soc-software-factory --sha <40-hex commit>
    factory.py verify  --target ../repo
    factory.py update  --target ../repo [--sha <new commit>]
    factory.py github-setup --repo OWNER/NAME [--apply]

Design: no telemetry, no hidden network access (docs/adr/0001). Files are copied or
rendered into the target so the change is reviewable as a normal diff. Existing files
are never overwritten: a conflicting file is left alone and the new version is written
next to it as <file>.factory-new. The lock file .factory/lock.json records the installed
version, the parameters, and the SHA-256 of every installed file, so `verify` detects
local changes and `update` only overwrites files that were not modified.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = ".factory/lock.json"
TOOLS = ("claude-code", "codex", "copilot")
SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # SHA-1 or SHA-256 object ids
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ORG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
OWNER_RE = re.compile(r"^@[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$")
PACKAGE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
TARGET_RE = re.compile(r"^py3\d{1,2}$")
PROFILES = {"python": {"dir": "assets/profiles/python", "protect": "ruff.toml Makefile"}}
RUFF_VERSION = "0.17.7"  # pinned; bump with a reviewed change
RULESET_PATH = "platform/github/rulesets/default-branch.json"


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
    for part in Path(rel).parts:
        path = path / part
        if os.path.islink(path):
            raise FactoryError("refusing to write through symlink: %s" % rel)
    root = os.path.realpath(target)
    if os.path.commonpath([os.path.realpath(path), root]) != root:
        raise FactoryError("destination escapes the target: %s" % rel)


def read_source(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


def source_ref():
    """Commit of the factory checkout, or 'unknown' (e.g. an unpacked archive)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def validate(params):
    if params["tool"] not in TOOLS:
        raise FactoryError("unknown tool %r (choose from %s)" % (params["tool"], ", ".join(TOOLS)))
    if not params.get("no_ci"):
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
    if profile and not TARGET_RE.fullmatch(params.get("python_target") or "py311"):
        raise FactoryError("--python-target must look like py311")
    if params.get("codeowners_org") and not ORG_RE.fullmatch(params["codeowners_org"]):
        raise FactoryError("invalid --with-codeowners organisation name")
    if params.get("codeowner") and not OWNER_RE.fullmatch(params["codeowner"]):
        raise FactoryError("--codeowner must look like @user or @org/team")
    if params.get("codeowner") and params.get("codeowners_org"):
        raise FactoryError("--codeowner and --with-codeowners are mutually exclusive")


def profile_files(params):
    """Files of the selected profile: config always, directory layout only with --scaffold."""
    base = ROOT / PROFILES[params["profile"]]["dir"]
    target = params.get("python_target") or "py311"
    package = params.get("scaffold") or ""
    subs = {
        "{{PYTHON_TARGET}}": target,
        "{{PYTHON_REQUIRES}}": "%s.%s" % (target[2], target[3:]),
        "{{PACKAGE}}": package,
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


def finish_workflow(text, params):
    """Replace the template markers with the profile's steps, or drop them."""
    profile = params.get("profile")
    out = []
    for line in text.split("\n"):
        marker = line.strip()
        if marker == "# {{PROTECT}}":
            if profile:
                out += ["        with:", '          protect: "%s"' % PROFILES[profile]["protect"]]
        elif marker == "# {{PROFILE_STEPS}}":
            if profile:
                out += [
                    "      - uses: %s/.github/actions/lint-python@%s"
                    % (params["factory_repo"], params["sha"]),
                    "        with:",
                    "          scope: %s" % ("all" if params.get("scaffold") else "changed"),
                    '          ruff-version: "%s"' % RUFF_VERSION,
                ]
        else:
            out.append(line)
    return "\n".join(out)


def render(params):
    """Return {relative path: content} for the given parameters."""
    validate(params)
    tool = params["tool"]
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
    elif tool == "copilot":
        files[".github/copilot-instructions.md"] = "Read and follow AGENTS.md at the repository root.\n"
    if not params.get("no_ci"):
        workflow = read_source("platform/github/templates/guardrails.yml")
        workflow = "\n".join(
            line
            for line in workflow.split("\n")
            if not line.startswith("# Copy to") and not line.startswith("# Replace OWNER")
        )
        workflow = (
            "# Installed by soc-software-factory (scripts/factory.py). "
            "The factory actions are pinned to a commit SHA;\n"
            "# the third-party actions they call still use version tags until the factory pins them.\n"
        ) + workflow.lstrip("\n")
        workflow = workflow.replace("OWNER/soc-software-factory", params["factory_repo"])
        workflow = workflow.replace("@<SHA>", "@" + params["sha"])
        files[".github/workflows/guardrails.yml"] = finish_workflow(workflow, params)
    if params.get("codeowners_org") or params.get("codeowner"):
        files[".github/CODEOWNERS"] = codeowners_text(params, tool)
    return files


def codeowners_text(params, tool):
    """CODEOWNERS from the template: teams under an org, or a single owner for every rule.

    Lines for the tool adapter and for the profile's protected files are added only when
    those files are installed, so the rule 4 check finds a specific owner for each of them.
    """
    text = read_source("platform/github/codeowners/CODEOWNERS.template")
    lines = [line for line in text.split("\n") if not line.startswith("/CLAUDE.md")]
    guard = "@ORG/security-owners"
    extra = []
    if tool == "claude-code":
        extra.append(("/CLAUDE.md", guard))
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
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise FactoryError("malformed lock file %s (%s)" % (LOCK_PATH, exc)) from exc
    if not isinstance(files, dict) or not isinstance(params, dict):
        raise FactoryError("malformed lock file %s" % LOCK_PATH)
    for rel in files:
        parts = Path(rel).parts
        if os.path.isabs(rel) or not parts or ".." in parts or "." in parts:
            raise FactoryError("lock file lists an unsafe path: %r" % rel)
    return data


def save_lock(target, params, locked):
    check_dest(target, LOCK_PATH)
    path = target / LOCK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "factory_version": read_source("VERSION").strip(),
        "source_ref": source_ref(),
        "params": params,
        "files": locked,
    }
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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


def checkout_warnings(params):
    """Warnings when the pinned SHA does not describe the checkout the files come from."""
    warnings = []
    ref = source_ref()
    if params.get("sha") and ref != "unknown" and params["sha"] != ref:
        warnings.append(
            "warning: --sha differs from this checkout (%s): the files come from the "
            "checkout, the workflow pins your SHA" % ref
        )
    try:
        dirty = subprocess.run(
            ["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout.strip()
        if dirty:
            warnings.append("warning: the factory checkout has uncommitted changes")
    except (OSError, subprocess.CalledProcessError):
        pass
    return warnings


def target_dir(arg):
    target = Path(arg).resolve()
    if not target.is_dir():
        raise FactoryError("target %s is not a directory" % target)
    return target


def params_from_args(args):
    return {
        "tool": args.tool,
        "factory_repo": args.factory_repo,
        "sha": args.sha,
        "no_ci": args.no_ci,
        "codeowners_org": args.with_codeowners,
        "codeowner": args.codeowner,
        "profile": args.profile,
        "scaffold": args.scaffold,
        "python_target": args.python_target,
    }


def cmd_install(args, log=print):
    """Install the assets into --target; exit 2 when some files conflict, 1 on error."""
    target = target_dir(args.target)
    if load_lock(target) is not None:
        raise FactoryError("already installed here: use `update`")
    params = params_from_args(args)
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
    params = dict(lock["params"])
    for key, value in (("sha", args.sha), ("factory_repo", args.factory_repo)):
        if value:
            params[key] = value
    files = render(params)
    for warning in checkout_warnings(params):
        log(warning)
    locked, conflicts = sync(target, files, lock["files"], args.dry_run, log, restore=args.restore)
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
            log("missing  %s" % rel)
        elif file_digest(path) != expected:
            drift += 1
            log("modified %s" % rel)
        else:
            log("ok       %s" % rel)
    log("factory %s (source %s)" % (lock["factory_version"], lock["source_ref"]))
    return 1 if drift else 0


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


def covers(wanted, found):
    """True when `found` contains everything in `wanted` (extra keys and list items are fine)."""
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(k in found and covers(v, found[k]) for k, v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(found, list) and all(any(covers(w, f) for f in found) for w in wanted)
    return wanted == found


def ruleset_drift(wanted, actual):
    """Differences between the wanted ruleset and the one on GitHub, as readable lines."""
    problems = []
    for key in ("name", "target", "enforcement", "conditions", "bypass_actors"):
        if not covers(wanted[key], actual.get(key)) or (
            key == "bypass_actors" and actual.get(key) != wanted[key]
        ):
            problems.append("%s: wanted %r, found %r" % (key, wanted[key], actual.get(key)))
    found = {rule["type"]: rule.get("parameters") or {} for rule in actual.get("rules", [])}
    for rule in wanted["rules"]:
        kind = rule["type"]
        if kind not in found:
            problems.append("rule %s is missing" % kind)
            continue
        for key, value in (rule.get("parameters") or {}).items():
            if not covers(value, found[kind].get(key)):
                problems.append("%s.%s: wanted %r, found %r" % (kind, key, value, found[kind].get(key)))
    return problems


def cmd_github_setup(args, log=print):
    """Check the repository ruleset against the factory's; --apply creates or fixes it and reads it back."""
    repo = args.repo
    if not REPO_RE.fullmatch(repo):
        raise FactoryError("--repo must look like OWNER/NAME")
    wanted = json.loads(read_source(RULESET_PATH))
    base = "repos/%s/rulesets" % repo

    def current():
        for item in gh_api([base]) or []:
            if item.get("name") == wanted["name"]:
                return gh_api(["%s/%s" % (base, item["id"])])
        return None

    actual = current()
    if actual is None:
        log("missing  ruleset %s" % wanted["name"])
        if not args.apply:
            log("run again with --apply to create it")
            return 1
        gh_api(["-X", "POST", base], wanted)
    else:
        problems = ruleset_drift(wanted, actual)
        for line in problems:
            log("differs  %s" % line)
        if not problems:
            log("ok       ruleset %s matches" % wanted["name"])
            return 0
        if not args.apply:
            log("run again with --apply to fix it")
            return 1
        gh_api(["-X", "PUT", "%s/%s" % (base, actual["id"])], wanted)
    # Read back: GitHub may accept a body and still drop a field (seen with the web import).
    problems = ruleset_drift(wanted, current() or {})
    for line in problems:
        log("differs  %s" % line)
    if problems:
        log("GitHub did not keep the wanted settings: fix them by hand in the repository rules")
        return 1
    log("applied  ruleset %s (read back and matching)" % wanted["name"])
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install", help="install assets into a target repository")
    install.add_argument("--tool", required=True, choices=TOOLS)
    install.add_argument("--target", required=True)
    install.add_argument("--factory-repo", help="OWNER/NAME of the repository holding the CI actions")
    install.add_argument("--sha", help="full commit SHA of the factory repository to pin")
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
    install.add_argument("--dry-run", action="store_true")
    install.set_defaults(func=cmd_install)

    update = sub.add_parser("update", help="re-render with the locked parameters")
    update.add_argument("--target", required=True)
    update.add_argument("--factory-repo")
    update.add_argument("--sha", help="new full commit SHA to pin")
    update.add_argument("--dry-run", action="store_true")
    update.add_argument("--restore", action="store_true", help="recreate installed files that were deleted")
    update.set_defaults(func=cmd_update)

    verify = sub.add_parser("verify", help="report missing or locally modified files")
    verify.add_argument("--target", required=True)
    verify.set_defaults(func=cmd_verify)

    setup = sub.add_parser("github-setup", help="check or apply the GitHub ruleset of a repository")
    setup.add_argument("--repo", required=True, help="OWNER/NAME of the code repository")
    setup.add_argument("--apply", action="store_true", help="create or fix the ruleset (default: check only)")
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
