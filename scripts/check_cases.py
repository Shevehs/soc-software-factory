#!/usr/bin/env python3
"""Check the validated test cases of a pull request against its tests (ADR 0010).

    check_cases.py --range BASE..HEAD [--strict]

Reads the case files (`docs/cases/*.md`) the pull request adds or changes, the commits' `Change-Class`
trailers, and the test files that name a case (`case: <file name>#<number>`). Reports to the log and, under
GitHub Actions, to the job summary. Exit code 0, unless --strict is given and a finding blocks; a git error
always fails. Standard library only: it runs as `python3 -I`, copied into repositories with the other checks.
"""

import argparse
import os
import re
import subprocess
import sys

CASES_DIR = "docs/cases/"
NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")
CASE_RE = re.compile(r"^(\d+)\. (.*)$")
REF_RE = re.compile(r"case: ([0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9-]+)#([0-9]+)")  # POSIX ERE too, for git grep
CLASS_LINE_RE = re.compile(r"^change-class[ \t]*:[ \t]*(.*?)[ \t]*$", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"<[^>]*>")
# The test files of the protected tests check (scripts/check_protected_tests.py), copied: a check run as
# `python3 -I` cannot import its neighbour. A unit test keeps the two the same.
TEST_PATTERNS = [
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
SECTIONS = {"## cases": "cases", "## added after approval": "added"}


class GitError(Exception):
    """A git command failed."""


def git(*args, quiet_codes=(0,)):
    """Output of a git command in this repository; GitError when its exit code is not in quiet_codes."""
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=false", *args], capture_output=True, text=True)
    except OSError as error:
        raise GitError("git %s: %s" % (" ".join(args), error)) from None
    if done.returncode not in quiet_codes:
        raise GitError("git %s: %s" % (" ".join(args), done.stderr.strip() or "exit %d" % done.returncode))
    return done.stdout


def pattern_to_regex(pattern):
    """A gitignore-style pattern as a regex: a copy of check_protected_tests.py, kept equal by a test."""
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


TEST_REGEXES = [pattern_to_regex(pattern) for pattern in TEST_PATTERNS]


def is_test_file(path):
    """True for a file whose case names count: a test file for the protected tests check."""
    return any(regex.match(path) for regex in TEST_REGEXES)


def declares_c3(message):
    """True when a commit message has a Change-Class trailer of C3, read as check_trailers.py reads it.

    Every line but the subject counts, the key in any letter case, CRLF accepted.
    """
    lines = message.replace("\r\n", "\n").replace("\r", "\n").split("\n")[1:]
    return any(m and m.group(1) == "C3" for m in map(CLASS_LINE_RE.match, lines))


def parse_cases(text):
    """{"class", "approved", "cases": {number: (section, text)}, "manual": {numbers}, "problems": [...]}.

    A case's text is its line and the indented lines below it, blanks collapsed. It is manual when the text
    before its `Scenario:` line ends with `(manual)`.
    """
    found = {"class": None, "approved": None, "cases": {}, "manual": set(), "problems": []}
    section, current, numbers, own = None, None, [], {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower() in SECTIONS:
            section, current = SECTIONS[stripped.lower()], None
            continue
        if line.startswith("#"):  # a heading; an indented `#` line is text
            section, current = None, None
            continue
        if line.startswith("Change-Class:") and found["class"] is None:
            found["class"] = line.split(":", 1)[1].strip()
        elif line.startswith("Approved by:") and found["approved"] is None:
            found["approved"] = line.split(":", 1)[1].strip()
        match = CASE_RE.match(line) if section else None
        if match:
            current = int(match.group(1))
            numbers.append(current)
            found["cases"][current] = [section, match.group(2)]
            own[current] = [match.group(2), True]  # the case's own text, still open
        elif current is not None and line.startswith("  ") and stripped:
            found["cases"][current][1] += " " + stripped
            if stripped.startswith("Scenario:"):
                own[current][1] = False
            elif own[current][1]:
                own[current][0] += " " + stripped
        elif not stripped:
            pass
        else:
            current = None
    for number, (sect, words) in found["cases"].items():
        found["cases"][number] = (sect, " ".join(words.split()))
    found["manual"] = {number for number, (words, _) in own.items() if is_manual(words)}
    for field, label in (("class", "Change-Class:"), ("approved", "Approved by:")):
        value = found[field]
        if not value or PLACEHOLDER_RE.search(value):
            found["problems"].append("no %s line" % label)
    if not numbers:
        found["problems"].append("no case under ## Cases or ## Added after approval")
    elif numbers != list(range(1, len(numbers) + 1)):
        found["problems"].append(
            "case numbers must run 1, 2, 3... with no gap or repeat (found %s)" % numbers
        )
    return found


def is_manual(text):
    """True when the case is checked by hand: its text ends with (manual)."""
    return text.rstrip(" .").endswith("(manual)")


def changes(old, new):
    """Sentences about the cases of `old` that `new` removed or changed, compared by number."""
    out = []
    for number, (section, text) in sorted(old["cases"].items()):
        if number not in new["cases"]:
            out.append("case %d was removed" % number)
            continue
        new_section, new_text = new["cases"][number]
        if new_section != section:
            out.append("case %d moved to another section" % number)
        if new_text != text or (number in new["manual"]) != (number in old["manual"]):
            what = "struck through" if new_text.startswith("~~") and not text.startswith("~~") else "reworded"
            if (number in new["manual"]) != (number in old["manual"]):
                what = "(manual) added or removed"
            out.append("case %d was %s" % (number, what))
    return out


def show(rev, path):
    """The text of `path` at `rev`, or None when it is not there."""
    try:
        return git("show", "%s:%s" % (rev, path))
    except GitError:
        return None


def first_version(base, head, path):
    """The case file at the merge base if it is there, else in the first commit of the range that adds it."""
    merge_base = git("merge-base", base, head).strip()
    text = show(merge_base, path)
    if text is not None:
        return text
    added = git(
        "log", "--reverse", "--format=%H", "--diff-filter=A", "%s..%s" % (base, head), "--", path
    ).split()
    return show(added[0], path) if added else None


def check(base, head):
    """(blocking, reported) findings for the range BASE..HEAD."""
    blocking, reported = [], []
    fields = git("diff", "--name-status", "-z", "--no-renames", "%s...%s" % (base, head)).split("\0")
    case_files, gone = [], []
    for status, path in zip(fields[0::2], fields[1::2]):
        if path == CASES_DIR + "README.md":  # the folder's own explanation, not a case file
            continue
        if not (path.startswith(CASES_DIR) and path.endswith(".md") and "/" not in path[len(CASES_DIR) :]):
            continue
        (gone if status.startswith("D") else case_files).append(path)
    for path in gone:
        reported.append("%s was deleted or renamed" % path)
    bodies = git("log", "--no-merges", "--format=%B%x00", "%s..%s" % (base, head), "--").split("\0")
    if any(declares_c3(body) for body in bodies) and not case_files:
        blocking.append(
            "a commit declares Change-Class: C3 and the pull request adds or changes no case file"
        )
    parsed = {}
    for path in case_files:
        name = path[len(CASES_DIR) : -len(".md")]
        if not NAME_RE.match(name):
            blocking.append("%s: the name must be YYYY-MM-DD-short-name.md" % path)
        found = parse_cases(show(head, path) or "")
        parsed[name] = found
        blocking += ["%s: %s" % (path, problem) for problem in found["problems"]]
        first = first_version(base, head, path)
        if first is not None:
            reported += [
                "%s: %s since the first version" % (path, c) for c in changes(parse_cases(first), found)
            ]
    named = set()
    for line in git("grep", "-z", "-n", "-I", "-E", REF_RE.pattern, head, "--", quiet_codes=(0, 1)).split(
        "\n"
    ):  # only a newline ends a line: a file's text may hold other line breaks
        if not line:
            continue
        if line.count("\0") < 2:
            continue  # the rest of a line cut by a newline in a file name
        where, number, rest = line.split("\0", 2)
        path = where[len(head) + 1 :]  # "<head>:<path>", the path kept whole
        if not is_test_file(path):
            continue
        for name, case in REF_RE.findall(rest):
            named.add((name, int(case)))
            text = show(head, "%s%s.md" % (CASES_DIR, name))
            if text is None:
                blocking.append("%s:%s names %s, which is not a case file" % (path, number, name))
            elif int(case) not in parse_cases(text)["cases"]:
                blocking.append(
                    "%s:%s names case %s of %s, which has no such case" % (path, number, case, name)
                )
    for name, found in sorted(parsed.items()):
        for number, (_, text) in sorted(found["cases"].items()):
            if number not in found["manual"] and not text.startswith("~~") and (name, number) not in named:
                blocking.append("%s%s.md: case %d is named by no test file" % (CASES_DIR, name, number))
    return blocking, reported


def main(argv=None):
    """Run the check; exit code 1 when --strict is given and a finding blocks, or when git fails."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--range", required=True, help="BASE..HEAD of the pull request")
    parser.add_argument(
        "--strict", action="store_true", help="fail on a blocking finding (ADR 0010, decision 3)"
    )
    args = parser.parse_args(argv)
    base, sep, head = args.range.partition("..")
    if not sep or not base or not head:
        parser.error("--range must name both commits: BASE..HEAD")
    try:
        blocking, reported = check(base, head)
    except GitError as error:
        print("FAIL cases: %s" % error)
        return 1
    mode = "fails" if args.strict else "reported (strict is off)"
    lines = ["%s: %s" % ("FAIL" if args.strict else "warning", item) for item in blocking]
    lines += ["note: %s" % item for item in reported]
    lines.append("cases: %d to fix, %s; %d to review" % (len(blocking), mode, len(reported)))
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write("### %s\n\n%s\n" % (lines[-1], "\n".join("- " + line for line in lines[:-1])))
    return 1 if args.strict and blocking else 0


if __name__ == "__main__":
    sys.exit(main())
