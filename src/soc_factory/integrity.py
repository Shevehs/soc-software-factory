"""Digests, safe writes, and whether an installed check or workflow was changed."""

import hashlib
import os
import re
import tempfile
from pathlib import Path

from soc_factory import copies, errors
from soc_factory.harnesses import claude_code, copilot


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
            raise errors.FactoryError("refusing to write through symlink: %s" % rel)
        if index < len(parts) and os.path.exists(path) and not os.path.isdir(path):
            raise errors.FactoryError("cannot create %s: %s is not a directory" % (rel, part))
        if index == len(parts) and os.path.isdir(path):
            raise errors.FactoryError("cannot write %s: it is a directory" % rel)
    root = os.path.realpath(target)
    if os.path.commonpath([os.path.realpath(path), root]) != root:
        raise errors.FactoryError("destination escapes the target: %s" % rel)


def is_check_file(rel):
    """True for the installed files that are controls: the workflow, the copied checks, the command guard."""
    return rel in (
        copies.WORKFLOW_PATH,
        claude_code.CLAUDE_GUARD,
        copilot.COPILOT_GUARD,
        copilot.COPILOT_HOOKS,
    ) or rel.startswith((".github/factory/", copies.VENDOR_SCRIPTS + "/"))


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
    if rel == copies.WORKFLOW_PATH:
        return workflow_state(found.decode("utf-8", "replace"), shipped)
    return "different"


def write(target, rel, content, dry_run):
    """Write a file of the target atomically, keeping its mode; nothing with dry_run."""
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


def workflow_text(target, files, locked, dry_run):
    """The workflow as this update leaves it: on disk, or in a dry run the one it would write."""
    if (
        dry_run
        and copies.WORKFLOW_PATH in files
        and locked.get(copies.WORKFLOW_PATH) == digest(files[copies.WORKFLOW_PATH])
    ):
        return files[copies.WORKFLOW_PATH]
    path = target / copies.WORKFLOW_PATH
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
