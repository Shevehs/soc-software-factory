#!/usr/bin/env python3
"""Check that modified or deleted existing tests are covered by CODEOWNERS (socle rule 4).

Rule 4: existing tests change only with their owners' agreement. The binding mechanism is
the ruleset's "require review from Code Owners". This script verifies its precondition:
every existing test file touched by a PR matches a *specific* CODEOWNERS rule with at least
one owner (catch-all rules such as `*` are ignored, otherwise the check could never fail).
CODEOWNERS is read from the base revision, as GitHub does, so a PR cannot grant itself
ownership. Added test files are not checked.

Known limits: it cannot tell a legitimate test change from a weakened one (the owner review
decides), and the default test patterns are a heuristic: pass --pattern for other layouts.
"""

import argparse
import re
import subprocess
import sys

DEFAULT_TEST_PATTERNS = [
    "tests/",
    "test/",
    "__tests__/",
    "spec/",
    "testdata/",
    "test_*.py",
    "*_test.py",
    "conftest.py",
    "*_test.go",
    "*.test.*",
    "*.spec.*",
    "*Test.java",
    "*Tests.java",
    "*_spec.rb",
]
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
CATCH_ALL = ("*", "/*", "**", "/**", "**/*", "/**/*")


def pattern_to_regex(pattern):
    """Translate a CODEOWNERS/gitignore-style pattern to a compiled regex."""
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
    suffix = "(?:/.*)?"  # a pattern also owns what is below a matching directory
    if pattern.endswith("/*"):
        suffix = ""  # `dir/*` owns direct children only
    return re.compile("^" + prefix + out + suffix + "$", re.DOTALL)  # a newline in a name stays in it


def parse_codeowners(text):
    """Return [(regex, owners, raw_pattern)] in file order."""
    rules = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        rules.append((pattern_to_regex(parts[0]), parts[1:], parts[0]))
    return rules


def owners_for(path, rules, ignore_catch_all=True):
    """Owners of a path: the last matching rule wins, as in GitHub.

    With ignore_catch_all, a path whose last matching rule is a catch-all (`*`) has no
    specific owner and returns []: a catch-all that comes after `tests/` really owns the tests.
    """
    owners = []
    last_raw = None
    for regex, rule_owners, raw in rules:
        if regex.match(path):
            owners, last_raw = rule_owners, raw
    if ignore_catch_all and last_raw in CATCH_ALL:
        return []
    return owners


def is_test_file(path, patterns=None):
    """True if the path looks like a test file under the given (or default) patterns."""
    return any(pattern_to_regex(p).match(path) for p in (patterns or DEFAULT_TEST_PATTERNS))


def changed_existing_files(base, head):
    """Paths modified, deleted, renamed (old path) or type-changed between two revisions.

    Uses the merge base (three-dot) so changes made on the base branch since the fork are
    not attributed to the PR, and NUL-separated output so non-ASCII names are not quoted.
    """
    result = subprocess.run(
        ["git", "diff", "--name-status", "-z", "-M", "--diff-filter=MDRT", "%s...%s" % (base, head), "--"],
        capture_output=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            "error: cannot diff %s...%s (shallow checkout or no merge base? use fetch-depth: 0): %s"
            % (base, head, result.stderr.decode("utf-8", "replace").strip())
        )
    out = result.stdout.decode("utf-8", "surrogateescape")
    fields = [f for f in out.split("\0") if f != ""]
    paths = []
    i = 0
    while i < len(fields):
        status = fields[i]
        if status.startswith(("R", "C")):
            paths.append(fields[i + 1])  # old path; the new path is covered when it is an existing test
            paths.append(fields[i + 2])
            i += 3
        else:
            paths.append(fields[i + 1])
            i += 2
    return paths


def read_codeowners(base):
    """CODEOWNERS text at the base revision (what GitHub enforces), or None."""
    for path in CODEOWNERS_PATHS:
        result = subprocess.run(["git", "show", "%s:%s" % (base, path)], capture_output=True)
        if result.returncode == 0:
            return result.stdout.decode("utf-8", "replace")
    return None


def main(argv=None):
    """Check BASE..HEAD; exit code 1 when a touched test or protected file has no specific owner."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument(
        "--pattern", action="append", help="test path pattern (repeatable; replaces the defaults)"
    )
    parser.add_argument(
        "--protect",
        action="append",
        default=[],
        help="extra protected path pattern, added to the test patterns (repeatable)",
    )
    parser.add_argument("--test-owners", help="a team that must be among the owners of a touched test")
    args = parser.parse_args(argv)

    text = read_codeowners(args.base)
    rules = parse_codeowners(text) if text is not None else []

    patterns = (args.pattern or DEFAULT_TEST_PATTERNS) + args.protect
    touched = sorted({p for p in changed_existing_files(args.base, args.head) if is_test_file(p, patterns)})
    if not touched:
        print("no existing protected file modified")
        return 0

    def covered(path):
        owners = owners_for(path, rules)
        return bool(owners) and (not args.test_owners or args.test_owners in owners)

    uncovered = [p for p in touched if not covered(p)]
    for path in uncovered:
        print(
            "ERROR %s: existing protected file modified but no specific CODEOWNERS owner "
            "at the base revision (rule 4)" % path
        )
    if uncovered:
        return 1
    for path in touched:
        print("NOTICE %s: owner review required (%s)" % (path, " ".join(owners_for(path, rules))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
