"""`soc-factory check --staged` and the git pre-commit hook (ADR 0004).

An aid on the workstation, never the enforcement: CI and the ruleset are what block. The staged files are
copied out of the index into a temporary folder and scanned there, so that no git setting or attribute of the
repository can hide them from a scanner, or name a program to run. Nothing in the repository is changed and
nothing uses the network. The repository being checked does not choose the scanner that runs, nor switch a
check off.

Functions take `error`, the exception class of the caller for user-facing errors, and `log`, a line printer.
"""

import hashlib
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

import check_unicode

MARKER = "# soc-factory pre-commit hook"
FOUND = 42  # gitleaks exit code asked for on a finding, so that it cannot be confused with a failure to run
INSTALL_GITLEAKS = (
    "install it (macOS: brew install gitleaks; otherwise your package manager or internal packages)"
)
SCANNER_FILES = (".gitleaks.toml", ".gitleaksignore")  # the repository's own gitleaks settings
# a partial clone must not fetch a missing object: no network, and no program named by the remote settings
NO_FETCH = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}


def git(root, *args):
    """A git command on the repository: no file system monitor the configuration may name, no fetch."""
    command = ["git", "-C", str(root), "-c", "core.fsmonitor=false", *args]
    return subprocess.run(command, capture_output=True, env=dict(os.environ, **NO_FETCH))


def clean(text):
    """Printable ASCII only: names and tool output may carry control characters."""
    return "".join(c if " " <= c <= "~" else "?" for c in text)


def repository_root(target, error):
    """Top of the work tree holding `target` (default: the current folder)."""
    result = git(target or ".", "rev-parse", "--show-toplevel")
    if result.returncode != 0:
        raise error("no repository to work on: run it in one, or pass --target")
    return Path(os.fsdecode(result.stdout).rstrip("\n")).resolve()


def inside(path, root):
    """True when the file, a link leading to it or what it points to is under `root`."""
    written = os.path.abspath(path)  # as given: a linked folder of the repository may become a real one
    places = (written, os.path.realpath(os.path.dirname(written)), os.path.realpath(path))
    return any(os.path.commonpath([place, str(root)]) == str(root) for place in places)


def work_trees(root):
    """Every work tree of the clone: they share its hooks."""
    listed = git(root, "worktree", "list", "--porcelain", "-z").stdout.split(b"\0")
    others = [Path(os.path.realpath(os.fsdecode(f[9:]))) for f in listed if f.startswith(b"worktree ")]
    if not others:  # git before 2.36 has no -z
        listed = git(root, "worktree", "list", "--porcelain").stdout.splitlines()
        others = [Path(os.path.realpath(os.fsdecode(f[9:]))) for f in listed if f.startswith(b"worktree ")]
    return [root, *others]


def find_scanner(root):
    """(path of gitleaks, None) or (None, why it cannot be used)."""
    found = shutil.which("gitleaks")
    if not found:
        return None, "gitleaks is not installed: " + INSTALL_GITLEAKS
    if inside(found, root):
        return None, "the gitleaks found is inside the repository: not run"
    return os.path.abspath(found), None


def staged_entries(root, error):
    """(path, mode, object id) of the files added or changed in the index."""
    result = git(root, "diff", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev", "--diff-filter=AMT")
    if result.returncode != 0:
        raise error("git cannot list the staged files: %s" % clean(result.stderr.decode("utf-8", "replace")))
    fields = result.stdout.split(b"\0")
    entries = []
    for meta, path in zip(fields[::2], fields[1::2]):
        parts = meta.split()
        entries.append((os.fsdecode(path), parts[1].decode("ascii"), parts[3].decode("ascii")))
    return entries


def export(root, entries, folder):
    """Copy the staged files into `folder` under their paths; return (copies by path, paths not copied)."""
    copies, unread = {}, []
    for path, mode, oid in entries:
        if mode not in ("100644", "100755"):  # symlinks and submodules hold no text of their own
            continue
        blob = git(root, "cat-file", "blob", oid)
        parts = Path(path).parts
        if blob.returncode != 0 or os.path.isabs(path) or ".." in parts:
            unread.append(path)
            continue
        copy = os.path.join(folder, path)
        try:  # "x": two names that are one on this file system must not overwrite each other
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            with open(copy, "xb") as handle:
                handle.write(blob.stdout)
        except OSError:
            unread.append(path)
            continue
        copies[path] = copy
    return copies, unread


def scanner_settings(root, folder):
    """gitleaks options for the settings files of the index, which are the ones CI will read."""
    options = []
    for name, option in zip(SCANNER_FILES, ("--config", "--gitleaks-ignore-path")):
        blob = git(root, "cat-file", "blob", ":" + name)
        if blob.returncode == 0:
            path = os.path.join(folder, name)
            with open(path, "wb") as handle:
                handle.write(blob.stdout)
            options += [option, path]
    return options


def secrets_check(root, files, settings, unread, log):
    """ "passed", "failed" or "not run" for the secret scan of the copied files."""
    scanner, why = find_scanner(root)
    if not scanner:
        log("not run  secrets: %s" % why)
        return "not run"
    command = [scanner, "dir", "--redact", "--verbose", "--no-banner", "--no-color", *settings]
    try:
        version = subprocess.run([scanner, "version"], cwd=files, capture_output=True)
        result = subprocess.run([*command, "--exit-code", str(FOUND), "."], cwd=files, capture_output=True)
    except OSError as exc:
        log("not run  secrets: gitleaks could not start (%s)" % exc.strerror)
        return "not run"
    name = "gitleaks %s" % clean(version.stdout.decode("utf-8", "replace").strip())
    if result.returncode == 0 and unread:
        log("not run  secrets: some staged files could not be copied")
        return "not run"
    if result.returncode == 0:
        log("passed   secrets (%s)" % name)
        return "passed"
    for line in (result.stdout + result.stderr).decode("utf-8", "replace").splitlines():
        log("         %s" % clean(line))
    if result.returncode == FOUND:
        log("failed   secrets (%s)" % name)
        return "failed"
    log("not run  secrets: %s ended with an error (exit %d)" % (name, result.returncode))
    return "not run"


def unicode_check(entries, copies, unread, log):
    """ "passed", "failed" or "not run" for invisible Unicode in the staged files and their names."""
    findings = []
    for path, _, _ in entries:
        for _, _, cp in check_unicode.scan_text("x" + path, path):
            findings.append("%s: U+%04X in the file name" % (ascii(path), cp))
    for path, copy in copies.items():
        for line, col, cp in check_unicode.scan_file(copy):
            findings.append("%s:%d:%d invisible/bidi character U+%04X" % (clean(path), line, col, cp))
    for line in findings:
        log("         %s" % line)
    if findings:
        log("failed   unicode")
        return "failed"
    if unread:
        log("not run  unicode: cannot read %s" % ", ".join(clean(p) for p in unread))
        return "not run"
    log("passed   unicode")
    return "passed"


def check_staged(target, error, log):
    """Scan what is staged. Exit code 0: both passed; 1: one failed; 2: none failed, one did not run."""
    root = repository_root(target, error)
    entries = staged_entries(root, error)
    with tempfile.TemporaryDirectory() as tmp:
        files, settings = os.path.join(tmp, "files"), os.path.join(tmp, "settings")
        os.mkdir(files)
        os.mkdir(settings)
        copies, unread = export(root, entries, files)
        options = scanner_settings(root, settings)
        states = [
            secrets_check(root, files, options, unread, log),
            unicode_check(entries, copies, unread, log),
        ]
    silencers = [os.path.basename(path) for path in options[1::2]]
    if silencers:
        log("note     secret findings can be silenced by: %s" % ", ".join(silencers))
    if "failed" in states:
        return 1
    return 2 if "not run" in states else 0


def hook_paths(root):
    """(the hook file git runs, the clone's own hooks folder)."""
    used = git(root, "rev-parse", "--git-path", "hooks")
    common = git(root, "rev-parse", "--git-common-dir")
    paths = [os.path.join(str(root), os.fsdecode(r.stdout).rstrip("\n")) for r in (used, common)]
    # the last part stays unresolved: a linked hooks folder must not count as the clone's own
    own_dir = os.path.join(os.path.realpath(paths[1]), "hooks")
    return Path(os.path.realpath(paths[0])) / "pre-commit", Path(own_dir)


def body_digest(body):
    """Short digest of a hook's commands, written in its marker line to notice an edit."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def our_hook(path):
    """True when the file is exactly a hook written by install(): an edited one is the user's."""
    if os.path.islink(path) or not path.is_file():
        return False
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n", 2)
    if len(lines) != 3 or not lines[1].startswith(MARKER + " "):
        return False
    return lines[1].split()[-1] == body_digest(lines[2])


def hook_runs(root):
    """True when git would run the factory's hook in this clone."""
    hook, own = hook_paths(root)
    return hook.parent == own and our_hook(hook) and os.access(hook, os.X_OK)


def install(target, command, error, log):
    """Write the pre-commit hook of this clone; `command` is how to run the factory, as full paths."""
    root = repository_root(target, error)
    hook, own = hook_paths(root)
    if os.path.islink(own):
        raise error("the hooks folder of this clone is a link: nothing installed")
    if hook.parent != own:
        raise error(
            "core.hooksPath points to %s: git would not run a hook of this clone, and writing there "
            "would reach other files or repositories" % clean(str(hook.parent))
        )
    if os.path.lexists(hook) and not our_hook(hook):
        raise error(
            "another or an edited pre-commit hook exists and is left untouched: %s" % clean(str(hook))
        )
    files = [part for part in command if os.path.isabs(part)]
    if any(inside(part, tree) for tree in work_trees(root) for part in files):
        raise error(
            "the hook would run a file of this repository, which a branch can change: "
            "install the command outside it (uv tool install) and run it from there"
        )
    scanner, why = find_scanner(root)
    if not scanner:
        raise error("nothing installed: %s" % why)
    lines = []
    for path in command:
        if os.path.isabs(path):
            gone = shlex.quote("soc-factory hook: %s is gone; install the hook again, or remove it" % path)
            lines.append("if [ ! -e %s ]; then echo %s >&2; exit 1; fi" % (shlex.quote(path), gone))
    lines.append("exec %s check --staged" % " ".join(shlex.quote(part) for part in command))
    body = "\n".join(lines) + "\n"
    marker = "%s (ADR 0004): an aid, CI is what blocks. Remove: soc-factory hook uninstall. %s"
    own.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\n%s\n%s" % (marker % (MARKER, body_digest(body)), body), encoding="utf-8")
    hook.chmod(0o755)
    log("installed %s (this clone only; `git commit --no-verify` skips it)" % clean(str(hook)))
    return 0


def uninstall(target, error, log):
    """Remove the hook written by install(), and no other."""
    root = repository_root(target, error)
    own = hook_paths(root)[1]
    if os.path.islink(own):
        raise error("the hooks folder of this clone is a link: remove the hook yourself")
    hook = own / "pre-commit"
    if not os.path.lexists(hook):
        log("no pre-commit hook in this clone")
        return 0
    if not our_hook(hook):
        raise error("this pre-commit hook was not written by the factory, or was edited: left untouched")
    hook.unlink()
    log("removed %s" % clean(str(hook)))
    return 0
