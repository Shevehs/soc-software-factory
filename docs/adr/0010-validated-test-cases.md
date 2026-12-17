# ADR 0010: Keep the validated test cases in the repository

Status: accepted (2026-12-17), with the decisions below. Being built: the check, then `plan-change` writing the file.

## Context

For a C3 (sensitive) change, a person validates the test cases before any code, and `specify-change` writes requirements
with scenarios. The cases stay in the conversation; only the specification is asked to go in the pull request
description. So, as the [lifecycle page](../lifecycle.md) says, nothing checks the specification against the tests, and
there is no record of who approved. A case can be dropped or weakened between the yes and the merge without anyone
noticing.

## Proposal

- One short file per change, `docs/cases/<date>-<short-name>.md`: the change class, the numbered cases in plain words,
  the scenario each one checks when there is one, and who approved (a handle or a role, since the repository may be
  public) and when.
- `plan-change` writes it after the yes and commits it alone, before any code.
- Each test that covers a case names the file and the number.
- A CI check reads the pull request's commits, not only its final content. It reports, and fails once switched on
  (Decisions, 3), when:
  - a commit carries `Change-Class: C3` and the pull request adds or changes no case file;
  - a case has no test that names it, or a test names a number the file does not have.
- It reports, without failing, a case present in the file's first version that was removed or reworded later.
- A case added after the approval, such as a stricter test, goes under "Added after approval", with no approver.

A changed case is legitimate when the person agrees to it. That is why this one only reports: the report brings the
change to the reviewer, who accepts or refuses it in their review.

Only C3 changes need the file.

## What it does not do

- The approver can be the author of the change: the file records a name, it does not prove who wrote it.
- The check runs on the pull request. After a squash or a rebase merge, the commits it read are gone.

- The check reads names. It does not tell whether a test really checks its case: the reviewer does.
- Nothing checks that the file came before the code. A file written late, with a case already dropped or weakened,
  counts as the first version.
- The class is what the author declares. A C3 change declared C2 (standard) needs no file.
- Someone who rewrites the branch history can replace the first version. The record shows what was written down, not
  what was approved: the proof stays the review on GitHub.
- A new file is covered by no specific code owner, only by the review of the whole pull request.

## Rejected for now

- **A test management platform:** an outside service that receives requirements and findings, and needs a registry
  review.
- **A lasting set of specifications for the whole product:** more to keep current. To reconsider if the per-change files
  are used.

## Decisions (2026-12-17)

The maintainers asked for these points to be settled so the record can be built; they can be changed in review.

1. **The files stay after the merge.** They are the record of what was approved; deleting them would leave only the
   pull request on GitHub, which a repository moved to another host loses.
2. **A case that is not an automated test** ends with `(manual)`, says who checks it and how, and needs no test
   naming it. The reviewer checks it was done.
3. **The check only reports at first.** Every C3 change of this repository would fail on the day it starts blocking,
   including the ones that build it. It blocks once the maintainers switch it on, with the `strict` input of its
   action (`.github/actions/cases`), after a few C3 changes have used it.

### The case file

- `docs/cases/<YYYY-MM-DD>-<short-name>.md`: the name matches `\d{4}-\d{2}-\d{2}-[a-z0-9-]+`.
- Two lines near the top: `Change-Class: C3` and `Approved by: <handle or role>, <YYYY-MM-DD>`. A placeholder left in
  angle brackets counts as missing. The check does not compare the dates.
- A `## Cases` section, and optionally `## Added after approval` after it (headings in any letter case).
- A case is a line that starts with its number, a dot and a space (`3. `). Lines below it indented by at least two
  spaces belong to it; a scenario goes there, as `Scenario: ...`. `(manual)` ends the case's text.
- Numbers start at 1 and run on across both sections, with no gap and no repeat. A case is never renumbered: one that
  is no longer wanted is struck through (`~~...~~`) and keeps its number.

### How a test names a case

- The text `case: <file name without .md>#<number>` anywhere on a line, in any comment syntax:
  `# case: 2026-12-17-scan-exceptions#3`. One line may name several cases; several tests may name one case.
- Only test files count, matched as the protected tests check matches them: under `tests/`, `test/` or `spec/`, or
  named `test_*.py`, `*_test.*`, `*.test.*` or `*.spec.*`. A name in a document does not cover a case.

### What `scripts/check_cases.py` reports

It reads the pull request's commits (base and head, as the trailer check) and the case files the pull request adds or
changes; older case files are not read. Standard library only, like the other checks. Each finding goes to the log and
the job summary.

| Finding | Blocks with `strict` |
| --- | --- |
| a commit declares `Change-Class: C3` (its trailer, read as the trailer check reads it) and the pull request adds or changes no case file | yes |
| a case file without `Change-Class:` or `Approved by:`, without cases, or with a gap or a repeat in its numbers | yes |
| a case without `(manual)` that no test file names | yes |
| a test file names a case file or a number that does not exist | yes |
| a case removed, reworded, struck through, moved between the two sections, or with `(manual)` added or removed, since the first version | no: the reviewer accepts or refuses it |
| a case file deleted or renamed | no |

The first version is the file at the merge base when it exists there, otherwise the one the pull request's first commit
that adds it holds. Cases are compared by number, their text with blanks collapsed. A case file added in a pull
request with no C3 commit is checked all the same. The C3 floor of [ADR 0012](0012-policy-source.md) makes a change to
`/.github/` or `AGENTS.md` C3: it needs a case file too, intended, since such a change steers agents or checks.

## What it does not do

- The check reads names. It does not tell whether a test really checks its case: the reviewer does.
- Nothing checks that the file came before the code. A file written late, with a case already dropped or weakened,
  counts as the first version.
- The class is what the author declares. A C3 change declared C2 (standard) needs no file.
- Someone who rewrites the branch history can replace the first version. The record shows what was written down, not
  what was approved: the proof stays the review on GitHub.
- A new file is covered by no specific code owner, only by the review of the whole pull request.

## Rejected for now

- **A test management platform:** an outside service that receives requirements and findings, and needs a registry
  review.
- **A lasting set of specifications for the whole product:** more to keep current. To reconsider if the per-change files
  are used.

## Decisions (2026-12-17)

The maintainers asked for these points to be settled so the record can be built; they can be changed in review.

1. **The files stay after the merge.** They are the record of what was approved; deleting them would leave only the
   pull request on GitHub, which a repository moved to another host loses.
2. **A case that is not an automated test** ends with `(manual)`, says who checks it and how, and needs no test
   naming it. The reviewer checks it was done.
3. **The check only reports at first.** Every C3 change of this repository would fail on the day it starts blocking,
   including the ones that build it. It blocks once the maintainers switch it on (`strict: "true"` in the workflow),
   after a few C3 changes have used it.

How it is written, so the check can read it:

- The file: `docs/cases/<YYYY-MM-DD>-<short-name>.md`, with a `## Cases` section of numbered lines (`1. ...`), an
  optional `## Added after approval` section numbered on from the last case, and a line `Approved by: <handle or
  role>, <date>`.
- A test names a case in a comment: `# case: <file name without .md>#<number>`, for example
  `# case: 2026-12-17-scan-exceptions#3`, in any tracked file but the case file.
- The check, `scripts/check_cases.py`, runs in CI on the pull request's commits, standard library only like the other
  checks. It reports:
  - a commit with `Change-Class: C3` in a pull request that adds or changes no case file;
  - a case without `(manual)` that no file names, and a name whose number the file does not have;
  - a case of the file's first version, in this pull request, that was removed or reworded later;
  - a case file without `Approved by:`.
