#!/usr/bin/env python3
"""Validate factory commit trailers (socle rules 6 and 8).

Trailers (see guardrails/github/README.md):

    Factory-Assisted: <tool>/<D0..D4>   or   none
    Change-Class: C1 | C2 | C3          required when Factory-Assisted is not "none"
    Ticket: ABC-123                     optional, format checked when present

Rule 6: D3 is limited to C1-C2, D4 to C1 (never C3 in D3/D4).

Known limit: the script can only check trailers that are present. Whether an
agent was actually used is declared by the author, never detected. With
--require every commit must carry a Factory-Assisted trailer ("none" is valid).
"""

import argparse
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

ALLOWED_CLASSES = {
    "D0": {"C1", "C2", "C3"},
    "D1": {"C1", "C2", "C3"},
    "D2": {"C1", "C2", "C3"},
    "D3": {"C1", "C2"},
    "D4": {"C1"},
}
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


def check_message(message, require=False):
    """Return a list of error strings for one commit message."""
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
        errors.append("Change-Class is required when Factory-Assisted is not 'none'")
        return errors
    level = assisted.rsplit("/", 1)[1]
    if CLASS_RE.match(klass) and klass not in ALLOWED_CLASSES[level]:
        errors.append("rule 6: %s is not allowed with %s (D3 is C1-C2 only, D4 is C1 only)" % (klass, level))
    return errors


def commits_in_range(rev_range):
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
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--range", required=True, help="git revision range, e.g. base..head")
    parser.add_argument(
        "--require", action="store_true", help="every commit must carry Factory-Assisted (none is valid)"
    )
    args = parser.parse_args(argv)

    failed = False
    for sha, message in commits_in_range(args.range):
        for error in check_message(message, require=args.require):
            failed = True
            print("ERROR %s: %s" % (sha[:7], error))
    if failed:
        return 1
    print("trailers OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
