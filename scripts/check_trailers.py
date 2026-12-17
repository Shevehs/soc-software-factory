#!/usr/bin/env python3
"""Validate factory commit trailers (socle rules 6 and 8).

Trailers (see guardrails/github/README.md):

    Factory-Assisted: <tool>/<D0..D4>   or   none
    Change-Class: C1 | C2 | C3          required when Factory-Assisted is not "none", or under a floor
    Ticket: ABC-123                     optional, format checked when present

Rule 6: which class each level may take comes from policy.json, next to this script (the shared
rules of the factory, ADR 0012): today D3 is limited to C1-C2, D4 to C1. The check fails when that
file is missing, unreadable or of a version it does not know.

Minimum class (ADR 0012): with --range BASE..HEAD, some paths raise a change to at least a class:
the factory's own, in policy.json (the files that steer agents and checks, C3, which the
repository's file cannot lower), and those the repository adds in .factory/policy.json, read at
BASE. When the pull request touches one, every commit must declare a Change-Class at or above it,
with or without an agent. The list is a floor, not a classifier: a sensitive change in a path nobody
listed is caught only by the reviewer.

Known limit: the script can only check trailers that are present. Whether an
agent was actually used is declared by the author, never detected. With
--require every commit must carry a Factory-Assisted trailer ("none" is valid).
"""

import argparse
import json
import os
import re
import subprocess
import sys

ASSISTED_RE = re.compile(r"^(none|[a-z0-9][a-z0-9._-]*/D[0-4])$")
CLASS_RE = re.compile(r"^C[1-3]$")
TICKET_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
FACTORY_KEYS = {"factory-assisted": "Factory-Assisted", "change-class": "Change-Class", "ticket": "Ticket"}
FACTORY_LINE_RE = re.compile(
    r"^(factory-assisted|change-class|ticket)[ \t]*:[ \t]*(.*?)[ \t]*$", re.IGNORECASE
)

POLICY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "policy.json")
POLICY_VERSIONS = (1,)  # the versions of policy.json this script reads


def load_policy(path=POLICY_PATH):
    """Return {level: set of classes} from the shared policy file; SystemExit when it cannot be used."""
    try:
        with open(path, encoding="utf-8") as handle:
            policy = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SystemExit("error: cannot read the factory policy %s: %s" % (path, exc)) from None
    version = policy.get("policy_version") if isinstance(policy, dict) else None
    if type(version) is not int or version not in POLICY_VERSIONS:  # not True, not 1.0
        raise SystemExit(
            "error: %s has a policy_version this check does not know: upgrade soc-factory" % path
        )
    classes, levels = policy.get("classes"), policy.get("levels")
    if (
        not isinstance(classes, list)
        or not all(isinstance(c, str) and CLASS_RE.match(c) for c in classes)
        or not isinstance(levels, dict)
        or sorted(levels) != ["D%d" % n for n in range(5)]
        or not all(
            isinstance(v, list) and v and all(isinstance(c, str) and c in classes for c in v)
            for v in levels.values()
        )
    ):
        raise SystemExit("error: %s is not a valid factory policy" % path)
    return {level: set(allowed) for level, allowed in levels.items()}


def rule_6_text(allowed):
    """The limits of rule 6 in words, from the policy: 'D3 is C1-C2 only, D4 is C1 only'."""
    every = set().union(*allowed.values())
    limits = [
        "%s is %s only" % (lvl, "-".join(sorted(c))) for lvl, c in sorted(allowed.items()) if c != every
    ]
    return ", ".join(limits) or "no limit"


ALLOWED_CLASSES = load_policy()

REPO_POLICY = ".factory/policy.json"  # the rules of the repository, read at the base commit
LOCK_PATH = ".factory/lock.json"
REPO_POLICY_VERSIONS = (1,)


def pattern_to_regex(pattern):
    """A CODEOWNERS pattern as a regex, the dialect of check_protected_tests.py (a test keeps them equal).

    Copied, not imported: the check runs as `python3 -I`, which does not look in its own folder.
    """
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    body = pattern.strip("/")
    out = ""
    i = 0
    while i < len(body):
        if body.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif body.startswith("**", i):
            out += ".*"
            i += 2
        elif body[i] == "*":
            out += "[^/]*"
            i += 1
        elif body[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(body[i])
            i += 1
    prefix = "" if anchored else "(?:.*/)?"
    suffix = "" if pattern.endswith("/*") else "(?:/.*)?"
    return re.compile("^" + prefix + out + suffix + "$", re.DOTALL)  # a newline in a name stays in it


def parse_repo_policy(text):
    """Return [(class, [(pattern, regex)], source)] from .factory/policy.json; ValueError if invalid."""
    policy = json.loads(text)
    version = policy.get("policy_version") if isinstance(policy, dict) else None
    if type(version) is not int or version not in REPO_POLICY_VERSIONS:
        raise ValueError("policy_version %r is not one this check knows: upgrade soc-factory" % (version,))
    return parse_floor(policy.get("minimum_class"), REPO_POLICY)


def parse_floor(entries, source):
    """Return [(class, [(pattern, regex)], source)] from a `minimum_class` list; ValueError when invalid."""
    if not isinstance(entries, list):
        raise ValueError("minimum_class must be a list")
    rules = []
    for entry in entries:
        klass = entry.get("class") if isinstance(entry, dict) else None
        paths = entry.get("paths") if isinstance(entry, dict) else None
        if not isinstance(klass, str) or not CLASS_RE.match(klass):
            raise ValueError("each entry needs a class C1, C2 or C3")
        if (
            not isinstance(paths, list)
            or not paths
            or not all(isinstance(p, str) and p.strip() for p in paths)
        ):
            raise ValueError("each entry needs a non-empty list of paths")
        rules.append((klass, [(p, pattern_to_regex(p)) for p in paths], source))
    return rules


def load_shared_floor(path=POLICY_PATH):
    """The factory's own `minimum_class`: paths a repository's file cannot lower; SystemExit when invalid."""
    try:
        with open(path, encoding="utf-8") as handle:
            return parse_floor(json.load(handle).get("minimum_class"), "the factory's policy")
    except (OSError, ValueError, AttributeError) as exc:
        raise SystemExit("error: %s is not a valid factory policy: %s" % (path, exc)) from None


SHARED_FLOOR = load_shared_floor()


def show(rev, path):
    """The text of `path` at `rev`, or None when it does not exist there; SystemExit on anything else."""
    exists = subprocess.run(["git", "cat-file", "-e", "%s^{commit}" % rev], capture_output=True)
    if exists.returncode != 0:
        raise SystemExit("error: cannot read commit %s (shallow checkout? use fetch-depth: 0)" % rev)
    kind = subprocess.run(["git", "cat-file", "-t", "%s:%s" % (rev, path)], capture_output=True, text=True)
    if kind.returncode != 0:
        return None  # the commit is there, the path is not
    if kind.stdout.strip() != "blob":
        raise SystemExit("error: %s at %s is not a file" % (path, rev))
    result = subprocess.run(["git", "cat-file", "blob", "%s:%s" % (rev, path)], capture_output=True)
    if result.returncode != 0:
        raise SystemExit("error: cannot read %s at %s" % (path, rev))
    return result.stdout.decode("utf-8", "replace")


def changed_paths(base, head):
    """Every path the pull request adds, changes, deletes or renames (both names), since the merge base."""
    result = subprocess.run(
        ["git", "diff", "--name-status", "-z", "-M", "%s...%s" % (base, head), "--"], capture_output=True
    )
    if result.returncode != 0:
        raise SystemExit(
            "error: cannot diff %s...%s (shallow checkout or no merge base? use fetch-depth: 0): %s"
            % (base, head, result.stderr.decode("utf-8", "replace").strip())
        )
    fields = [f for f in result.stdout.decode("utf-8", "surrogateescape").split("\0") if f]
    paths, i = [], 0
    while i < len(fields):
        width = 3 if fields[i].startswith(("R", "C")) else 2
        paths += fields[i + 1 : i + width]
        i += width
    return paths


def minimum_class(base, head):
    """(class, path, source) the pull request cannot go below, or None; SystemExit when the base's rules fail.

    The factory's own paths always apply; the repository's are added when it has them at the base.
    """
    rules = list(SHARED_FLOOR) + repo_floor(base)
    floor = None
    for path in changed_paths(base, head):
        for klass, patterns, source in rules:
            if any(regex.fullmatch(path) for _, regex in patterns) and (floor is None or klass > floor[0]):
                floor = (klass, path, source)
    return floor


def repo_floor(base):
    """The rules of .factory/policy.json at `base`, [] when the repository has none."""
    lock_text = show(base, LOCK_PATH)
    if lock_text is None:
        return []  # not installed at the base: no rules of the repository
    try:
        files = json.loads(lock_text).get("files")
    except (ValueError, AttributeError):
        files = None
    if not isinstance(files, dict):
        raise SystemExit("error: %s at %s cannot be read" % (LOCK_PATH, base))
    listed = REPO_POLICY in files
    text = show(base, REPO_POLICY)
    if text is None:
        if listed:
            raise SystemExit("error: %s is listed in %s at %s but missing" % (REPO_POLICY, LOCK_PATH, base))
        return []  # installed before the file existed
    try:
        return parse_repo_policy(text)
    except (ValueError, AttributeError) as exc:
        raise SystemExit("error: %s at %s is not valid: %s" % (REPO_POLICY, base, exc)) from None


SINGLE_VALUED = ("Factory-Assisted", "Change-Class", "Ticket")


def parse_trailers(message):
    """Return {canonical key: [values]} for the factory trailers of a commit message.

    Keys are matched case-insensitively (as git does). Every line of the body is
    inspected, not only the last paragraph: a ``Co-Authored-By`` paragraph added after the
    factory trailers, or one prose line in the block, must not hide them. The subject line
    (first line) is never a trailer. CRLF line endings are accepted.
    """
    trailers = {}
    lines = message.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for line in lines[1:]:
        match = FACTORY_LINE_RE.match(line)
        if match:
            trailers.setdefault(FACTORY_KEYS[match.group(1).lower()], []).append(match.group(2))
    return trailers


def check_message(message, require=False, floor=None):
    """Return a list of error strings for one commit message; `floor` comes from minimum_class.

    Under a floor every commit declares a class, with or without an agent.
    """
    trailers = parse_trailers(message)
    errors = []
    for key in SINGLE_VALUED:
        if len(trailers.get(key, [])) > 1:
            errors.append("duplicate trailer: %s" % key)
    if errors:
        return errors

    assisted = trailers.get("Factory-Assisted", [None])[0]
    klass = trailers.get("Change-Class", [None])[0]
    ticket = trailers.get("Ticket", [None])[0]

    if ticket is not None and not TICKET_RE.match(ticket):
        errors.append("Ticket %r does not match %s" % (ticket, TICKET_RE.pattern))
    if klass is not None and not CLASS_RE.match(klass):
        errors.append("Change-Class %r must be C1, C2 or C3" % klass)
    if floor and klass is None:
        errors.append(
            "missing Change-Class: the pull request touches %s, at least %s (%s), with or without an agent"
            % (floor[1], floor[0], floor[2])
        )
    elif floor and CLASS_RE.match(klass) and klass < floor[0]:
        errors.append(
            "Change-Class %s is below %s, the minimum for %s (%s)" % (klass, floor[0], floor[1], floor[2])
        )

    if assisted is None:
        if require:
            errors.append("missing Factory-Assisted trailer (use 'none' if no agent was used)")
        return errors
    if not ASSISTED_RE.match(assisted):
        errors.append("Factory-Assisted %r must be 'none' or <tool>/D0..D4" % assisted)
        return errors
    if assisted == "none":
        return errors

    if klass is None:
        if not floor:  # already reported above
            errors.append("Change-Class is required when Factory-Assisted is not 'none'")
        return errors
    level = assisted.rsplit("/", 1)[1]
    if CLASS_RE.match(klass) and klass not in ALLOWED_CLASSES[level]:
        errors.append("rule 6: %s is not allowed with %s (%s)" % (klass, level, rule_6_text(ALLOWED_CLASSES)))
    return errors


def commits_in_range(rev_range):
    """[(sha, message)] of a revision range, merges left out; exits when git cannot list them."""
    result = subprocess.run(
        ["git", "log", "--no-merges", "--format=%H%x1f%B%x1e", rev_range, "--"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            "error: cannot list commits of %s (shallow checkout? use fetch-depth: 0): %s"
            % (rev_range, result.stderr.strip())
        )
    out = result.stdout
    commits = []
    for chunk in out.split("\x1e"):
        chunk = chunk.strip("\n")
        if not chunk.strip():
            continue
        sha, _, message = chunk.partition("\x1f")
        commits.append((sha.strip(), message))
    return commits


def main(argv=None):
    """Check every commit of --range; exit code 1 when a trailer is missing, invalid or too low."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--range", required=True, help="git revision range, e.g. base..head")
    parser.add_argument(
        "--require", action="store_true", help="every commit must carry Factory-Assisted (none is valid)"
    )
    args = parser.parse_args(argv)

    floor = None
    if "..." in args.range:
        raise SystemExit("error: --range must be BASE..HEAD (two dots), not %s" % args.range)
    if ".." in args.range:
        base, head = args.range.split("..", 1)
        if not base or not head:
            raise SystemExit("error: --range must name both commits: BASE..HEAD")
        floor = minimum_class(base, head)
    else:
        print(
            "note: --range is not BASE..HEAD, so the minimum class of the paths is not checked",
            file=sys.stderr,
        )
    failed = False
    for sha, message in commits_in_range(args.range):
        for error in check_message(message, require=args.require, floor=floor):
            failed = True
            print("ERROR %s: %s" % (sha[:7], error))
    if failed:
        return 1
    print("trailers OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
