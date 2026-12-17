#!/usr/bin/env python3
"""Read the results of a dependency or code scan, apply the threshold and the exceptions (ADR 0014).

    check_scan.py --scanner deps --results osv.json [--exceptions .factory/scan-exceptions.json]
    check_scan.py --scanner sast --results bandit.json

`deps` reads OSV-Scanner's JSON: every known vulnerability fails. `sast` reads Bandit's JSON: a finding of
medium or high severity, with medium or high confidence, fails; the others are listed. A finding listed in the
exceptions file, with a reason, an owner and an expiry date not yet past, does not fail. Results go to the log
and, under GitHub Actions, to the job summary.

Exit code 0 when nothing fails, 1 otherwise: a result or exceptions file that cannot be read fails too, never
a silent pass. Standard library only: it runs as `python3 -I`, copied into repositories with the other checks.
"""

import argparse
import datetime
import json
import os
import re
import sys

SCANNERS = ("deps", "sast")
FAILING_LEVELS = ("MEDIUM", "HIGH")  # sast: both severity and confidence must be one of these
MAX_DAYS = 366  # an exception expires at most a year ahead
FIELDS = ("scanner", "id", "reason", "owner", "expires")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ScanError(Exception):
    """A result or exceptions file that cannot be used."""


def load_json(path, what):
    """The parsed JSON of `path`; a missing or unreadable file is a ScanError naming `what`."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise ScanError("cannot read the %s %s: %s" % (what, path, error)) from None


def normal_path(path, root=""):
    """A path as the exceptions file writes it: `/` only, without `root`, no leading `./` or `/`."""
    path = path.replace("\\", "/")
    root = root.replace("\\", "/").rstrip("/")
    if root and (path == root or path.startswith(root + "/")):
        path = path[len(root) :]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def load_exceptions(path, today):
    """(entries in force, problems) from the exceptions file; a missing file has no entries.

    A problem is a sentence about an entry that does not apply: expired, or ahead of the limit. A file that is
    not valid, or an entry that misses a field, raises ScanError.
    """
    if not path or not os.path.exists(path):
        return [], []
    data = load_json(path, "exceptions file")
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("exceptions"), list):
        raise ScanError('%s: expected {"version": 1, "exceptions": [...]}' % path)
    entries, problems = [], []
    for number, entry in enumerate(data["exceptions"], 1):
        where = "%s: exception %d" % (path, number)
        if not isinstance(entry, dict):
            raise ScanError("%s is not an object" % where)
        missing = [
            field for field in FIELDS if not isinstance(entry.get(field), str) or not entry[field].strip()
        ]
        if missing:
            raise ScanError("%s misses %s" % (where, ", ".join(missing)))
        if entry["scanner"] not in SCANNERS:
            raise ScanError("%s: scanner must be one of %s" % (where, ", ".join(SCANNERS)))
        if entry["scanner"] == "sast" and not (isinstance(entry.get("path"), str) and entry["path"].strip()):
            raise ScanError("%s: a sast exception names the file it covers (path)" % where)
        try:
            if not DATE_RE.match(entry["expires"]):
                raise ValueError(entry["expires"])
            expires = datetime.date.fromisoformat(entry["expires"])
        except ValueError:
            raise ScanError("%s: expires must be a date, YYYY-MM-DD" % where) from None
        label = "%s (%s %s)" % (where, entry["scanner"], entry["id"])
        if expires < today:
            problems.append("%s expired on %s: it no longer applies" % (label, entry["expires"]))
        elif (expires - today).days > MAX_DAYS:
            problems.append("%s expires more than a year ahead: it does not apply" % label)
        else:
            entries.append(entry)
    return entries, problems


def deps_findings(data, root=""):
    """One finding per vulnerability of each package, from OSV-Scanner's JSON; paths without `root`."""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ScanError("not OSV-Scanner JSON: no results list")
    findings = []
    for result in data["results"]:
        source = normal_path((result.get("source") or {}).get("path", ""), root)
        for package in result.get("packages") or []:
            info = package.get("package") or {}
            name = "%s %s" % (info.get("name", "?"), info.get("version", "?"))
            groups = package.get("groups") or [
                {"ids": [vuln.get("id", "?")], "aliases": vuln.get("aliases") or []}
                for vuln in package.get("vulnerabilities") or []
            ]
            for group in groups:
                ids = list(group.get("ids") or [])
                names = {n.upper() for n in ids + list(group.get("aliases") or [])}
                severity = group.get("max_severity") or "no score"
                findings.append(
                    {
                        "key": ids[0] if ids else "?",
                        "names": names,
                        "where": "%s in %s" % (name, source or "?"),
                        "level": severity,
                        "fails": True,
                    }
                )
    return findings


def sast_findings(data, root=""):
    """One finding per Bandit result, paths without `root`; a file Bandit could not read is an error."""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ScanError("not Bandit JSON: no results list")
    if data.get("errors"):
        names = ", ".join(normal_path(str(error.get("filename", "?")), root) for error in data["errors"])
        raise ScanError("Bandit could not read: %s" % names)
    findings = []
    for result in data["results"]:
        severity = str(result.get("issue_severity", "")).upper()
        confidence = str(result.get("issue_confidence", "")).upper()
        path = normal_path(str(result.get("filename", "")), root)
        findings.append(
            {
                "key": str(result.get("test_id", "?")),
                "names": {str(result.get("test_id", "")).upper()},
                "path": path,
                "where": "%s:%s %s" % (path, result.get("line_number", "?"), result.get("issue_text", "")),
                "level": "%s severity, %s confidence" % (severity.lower(), confidence.lower()),
                "fails": severity in FAILING_LEVELS and confidence in FAILING_LEVELS,
            }
        )
    return findings


def matches(entry, finding, scanner):
    """Whether an exception covers a finding of `scanner`."""
    if entry["scanner"] != scanner or entry["id"].strip().upper() not in finding["names"]:
        return False
    return scanner != "sast" or normal_path(entry["path"].strip()) == finding["path"]


def evaluate(scanner, findings, entries):
    """(failing, accepted, listed, unused) after applying the exceptions in force."""
    failing, accepted, listed = [], [], []
    used = set()
    for finding in findings:
        covering = [i for i, entry in enumerate(entries) if matches(entry, finding, scanner)]
        used.update(covering)
        if covering:
            accepted.append((finding, entries[covering[0]]))
        elif finding["fails"]:
            failing.append(finding)
        else:
            listed.append(finding)
    unused = [entry for i, entry in enumerate(entries) if entry["scanner"] == scanner and i not in used]
    return failing, accepted, listed, unused


def report(scanner, failing, accepted, listed, unused, problems):
    """The log lines and the Markdown summary."""
    lines, rows = [], []
    for finding in failing:
        lines.append("FAIL %s %s (%s)" % (finding["key"], finding["where"], finding["level"]))
        rows.append(("fails", finding["key"], finding["where"], finding["level"]))
    for finding, entry in accepted:
        lines.append(
            "accepted %s %s: %s (%s, until %s)"
            % (finding["key"], finding["where"], entry["reason"], entry["owner"], entry["expires"])
        )
        rows.append(
            ("accepted until %s" % entry["expires"], finding["key"], finding["where"], finding["level"])
        )
    for finding in listed:
        lines.append("listed %s %s (%s)" % (finding["key"], finding["where"], finding["level"]))
        rows.append(("listed", finding["key"], finding["where"], finding["level"]))
    for problem in problems:
        lines.append("warning: %s" % problem)
    for entry in unused:
        lines.append("note: exception %s %s matches no finding: remove it" % (entry["scanner"], entry["id"]))
    verdict = "%s: %d failing, %d accepted, %d listed" % (scanner, len(failing), len(accepted), len(listed))
    lines.append(verdict)
    summary = ["### %s" % verdict, ""]
    if rows:
        summary += ["| Result | Id | Where | Level |", "| --- | --- | --- | --- |"]
        summary += [
            "| %s |" % " | ".join(" ".join(cell.split()).replace("|", "\\|") for cell in row) for row in rows
        ]
    summary += ["- %s" % line for line in lines if line.startswith(("warning:", "note:"))]
    return lines, "\n".join(summary) + "\n"


def write_summary(text):
    """Append to the job summary, under GitHub Actions only."""
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)


def main(argv=None):
    """Run the check; the exit code is 1 when a finding fails or a file cannot be used, 0 otherwise."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scanner", choices=SCANNERS, required=True)
    parser.add_argument("--results", required=True, help="the tool's JSON output")
    parser.add_argument("--exceptions", default=".factory/scan-exceptions.json")
    parser.add_argument("--root", default="", help="prefix to strip from the paths the tool reports")
    parser.add_argument("--today", help=argparse.SUPPRESS)  # tests: the date the expiry is compared with
    args = parser.parse_args(argv)
    now = datetime.datetime.now(datetime.timezone.utc).date()  # the runners' day, wherever this runs
    today = datetime.date.fromisoformat(args.today) if args.today else now
    try:
        entries, problems = load_exceptions(args.exceptions, today)
        data = load_json(args.results, "%s results" % args.scanner)
        reader = deps_findings if args.scanner == "deps" else sast_findings
        findings = reader(data, args.root)
    except ScanError as error:
        print("FAIL %s: %s" % (args.scanner, error))
        write_summary("### %s: FAIL\n\n%s\n" % (args.scanner, error))
        return 1
    failing, accepted, listed, unused = evaluate(args.scanner, findings, entries)
    lines, summary = report(args.scanner, failing, accepted, listed, unused, problems)
    print("\n".join(lines))
    write_summary(summary)
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
