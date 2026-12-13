"""Write assets/STATUS.md from the skill folders and their review records (for this repository only).

Each shipped skill has assets/skills/<name>/review.json: status, fingerprint of SKILL.md, reviewer, date,
evidence and teams. A new or changed skill is a Candidate; only a person raises a status, by editing the
record. Run this after either: the table is generated, never edited by hand.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import factory  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "python3 scripts/registry.py"
RECORD = "review.json"
SHIPPED_FILES = ("SKILL.md",)  # what the installer copies from a skill folder
KEPT_FILES = SHIPPED_FILES + ("TRIAL.md", RECORD)
NOT_REVIEWED = "none yet: trial and security review pending"
STATUSES = ("Candidate", "Experimental", "Proven", "Standard", "Retired")
FIELDS = ("status", "evidence", "teams", "fingerprint", "reviewer", "date")


class RegistryError(Exception):
    """A record or the registry cannot be used; the message names the file."""


def cells(line):
    """The cells of one row of a Markdown table."""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def split_table(text):
    """Return the lines before the rows of the registry table, the rows, and the lines after."""
    lines = text.split("\n")
    header = [n for n, line in enumerate(lines) if line.startswith("| Asset |")]
    if not header:
        raise RegistryError("assets/STATUS.md: the table starting with '| Asset |' is missing")
    start = header[0] + 2
    end = start
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    return lines[:start], lines[start:end], lines[end:]


def skill_folders(root):
    """{name: folder} of the skills the installer ships."""
    found = (path.parent for path in (root / "assets/skills").glob("*/SKILL.md"))
    return {folder.name: folder for folder in found if folder.name != factory.SETUP_SKILL}


def read_record(root, path):
    """A review record from disk, refused when it would be lost or would break the table."""
    where = path.relative_to(root).as_posix()
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RegistryError("%s: cannot be read (%s)" % (where, error)) from error
    if not isinstance(record, dict) or any(field not in record for field in FIELDS):
        raise RegistryError("%s: needs the fields %s" % (where, ", ".join(FIELDS)))
    for field in FIELDS:
        value = record[field]
        if not isinstance(value, str) or any(c in value for c in "|\r\n"):
            raise RegistryError("%s: %s must be one line of text without '|'" % (where, field))
    if record["status"] not in STATUSES:
        raise RegistryError("%s: status must be one of %s" % (where, ", ".join(STATUSES)))
    return record


def generate(root):
    """Return the registry text and the records as they should be: {folder: record}."""
    before, rows, after = split_table((root / "assets/STATUS.md").read_text(encoding="utf-8"))
    known, others = {}, []
    for row in rows:
        values = cells(row)
        if len(values) == 5 and values[1] == "skill":
            known[values[0].strip("`")] = values
        elif values[0] != "_none yet_":  # not a row this script writes: leave it as it is
            others.append(row)
    records, table = {}, {}
    for name, folder in skill_folders(root).items():
        row = known.get(name)
        path = folder / RECORD
        if path.is_file():
            record = read_record(root, path)
        else:
            record = {"evidence": row[3] if row else NOT_REVIEWED, "teams": row[4] if row else "none"}
        fingerprint = factory.digest((folder / "SKILL.md").read_text(encoding="utf-8"))
        if record.get("fingerprint") != fingerprint:  # new or changed: nobody has reviewed this text
            record.update(status="Candidate", fingerprint=fingerprint, reviewer="", date="")
        records[folder] = record
        table[name] = [record["status"], record["evidence"], record["teams"]]
    for row in others:
        if cells(row)[0].strip("`") in set(table) | set(known):
            raise RegistryError("assets/STATUS.md: remove the second or malformed row: %s" % row)
    for name, row in known.items():
        if name not in table:  # no longer shipped
            table[name] = ["Retired", row[3], row[4]]
    lines = ["| `%s` | skill | %s | %s | %s |" % ((name,) + tuple(table[name])) for name in sorted(table)]
    return "\n".join(before + lines + others + after), records


def record_text(record):
    """A review record as it is written on disk."""
    return json.dumps(record, indent=2, sort_keys=True) + "\n"


def extra_files(root):
    """Files of a skill folder that the installer would silently leave behind."""
    return [
        path.relative_to(root).as_posix()
        for folder in skill_folders(root).values()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
        and not path.name.startswith(".")
        and path.relative_to(folder).as_posix() not in KEPT_FILES
    ]


def problems(root):
    """One line per reason the registry cannot be trusted; an empty list when it can."""
    text, records = generate(root)
    found = [
        "%s: the installer would not ship this file (only %s)" % (rel, ", ".join(SHIPPED_FILES))
        for rel in extra_files(root)
    ]
    stale = (root / "assets/STATUS.md").read_text(encoding="utf-8") != text
    for folder, record in records.items():
        path = folder / RECORD
        stale = stale or not path.is_file() or json.loads(path.read_text(encoding="utf-8")) != record
    if stale:
        found.append("the asset registry is out of date: run %s" % COMMAND)
    return found


def update(root):
    """Write the records and the registry table; return the rows that were replaced."""
    text, records = generate(root)  # everything is read and checked before the first write
    new_rows = split_table(text)[1]
    old_rows = split_table((root / "assets/STATUS.md").read_text(encoding="utf-8"))[1]
    for folder, record in records.items():
        (folder / RECORD).write_text(record_text(record), encoding="utf-8")
    (root / "assets/STATUS.md").write_text(text, encoding="utf-8")
    return [row for row in old_rows if row not in new_rows]


def main(argv=None):
    """Update the registry, or with --check only report what is wrong."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="write nothing")
    args = parser.parse_args(argv)
    try:
        if not args.check:
            for row in update(ROOT):
                print("replaced: %s" % row)
        found = problems(ROOT)
    except RegistryError as error:
        found = [str(error)]
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
