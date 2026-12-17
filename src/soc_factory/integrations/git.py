"""Git: running it, the repository a command works on, and where the factory itself comes from."""

import json
import re
import subprocess
from pathlib import Path

from soc_factory import errors, paths


def source_ref():
    """Commit the factory files come from, or 'unknown' (e.g. an unpacked archive).

    A packaged command reads the commit recorded at build time: it never asks git about the
    directory it happens to be installed in.
    """
    if paths.PACKAGED:
        recorded = paths.ROOT / "COMMIT"
        if recorded.is_file():
            return recorded.read_text(encoding="utf-8").strip()
        return install_record()[1] or "unknown"  # a git install: the installer recorded the commit
    try:
        out = subprocess.run(
            ["git", "-C", str(paths.ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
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
    if paths.PACKAGED:
        url = install_record()[0]
    else:
        try:
            url = subprocess.run(
                ["git", "-C", str(paths.ROOT), "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    match = REMOTE_RE.search(url)
    return "%s/%s" % match.groups() if match else None


def current_repository():
    """Root of the git repository the command is run in, the default --target."""
    try:
        root = Path(git(".", "rev-parse", "--show-toplevel")).resolve()
    except errors.FactoryError as exc:
        raise errors.FactoryError(
            "no repository to work on: run it in one, or pass --target (%s)" % exc
        ) from None
    # never guessed: the factory (any clone or worktree of it), or a home folder kept under git
    if (root / "scripts/factory.py").is_file() and (root / "assets/templates").is_dir():
        raise errors.FactoryError("this is the factory itself: pass --target <repository>")
    if root == Path.home().resolve():
        raise errors.FactoryError("your home folder is a git repository: pass --target <repository>")
    return root


def target_dir(arg):
    """The target repository: the given directory, else the repository of the current one."""
    if arg is None:
        return current_repository()
    target = Path(arg).resolve()
    if not target.is_dir():
        raise errors.FactoryError("target %s is not a directory" % target)
    return target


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
        raise errors.FactoryError("git is not installed or not on PATH") from None
    if proc.returncode != 0:
        if any(holds_secret(a) for a in args):  # no part of it is safe to repeat, git's own message included
            raise errors.FactoryError(
                "git %s failed (the address holds a credential: nothing more is shown)" % args[0]
            )
        message = "git %s failed: %s" % (" ".join(args), (proc.stderr or proc.stdout).strip())
        # an address can hold a token: never print what stands before the host
        message = re.sub(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s]*@", r"\1", message)
        # git can echo an address it read from its own configuration, such as `origin`
        raise errors.FactoryError(re.sub(r"([A-Za-z][\w+.-]*://)[^\n]*[@?][^\n]*", r"\1<hidden>", message))
    return proc.stdout.strip()
