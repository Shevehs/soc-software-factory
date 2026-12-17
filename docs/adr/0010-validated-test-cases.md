# ADR 0010: Keep the validated test cases in the repository

Status: accepted (2026-12-17), with the decisions below. Being built: the check (`scripts/check_cases.py`, reporting
only) and `plan-change` writing the file.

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
- After a squash or a rebase merge, the pull request's commits are gone: the first version of a case file is then
  only in the pull request on GitHub.
- The check reads names. It does not tell whether a test really checks its case: the reviewer does.
- Nothing checks that the file came before the code. A file written late, with a case already dropped or weakened,
  counts as the first version.
- The class is what the author declares. A C3 change declared C2 (standard) needs no file.
- Someone who rewrites the branch history can replace the first version. The record shows what was written down, not
  what was approved: the proof stays the review on GitHub.
- A new file is covered by no specific code owner, only by the review of the whole pull request.

## Open for the maintainers

Raised by the architecture review of the build; the record does not settle them.

1. **A verifiable approver.** `Approved by` is what the author writes. Require it to match a reviewer who approved the
   pull request (a later check), or is a declared record enough for C3?
2. **The C3 floor.** Every change to `/.github/`, `AGENTS.md` or `.factory/` is C3 ([ADR 0012](0012-policy-source.md)),
   so most case files will be for configuration changes, which can turn them into a ritual. An exemption for those, or
   accept it?
3. **One list of test files.** The check uses the protected tests check's default list, not the `--protect` or
   `--pattern` options a repository gives that check, and misses layouts such as `*_test.rs` or detection-rule tests.
   One list for both, in `scripts/policy.json` or `.factory/policy.json`?
4. **A case edited later.** A later pull request that rewords an approved case is reported against the version on the
   default branch, not the first approval. Enough, or keep the approval somewhere the change cannot reach?
5. **Who sees a case file.** Should the second C3 reviewer, once required, cover `docs/cases/` too?

## Rejected for now

- **A test management platform:** an outside service that receives requirements and findings, and needs a registry
  review.
- **A lasting set of specifications for the whole product:** more to keep current. To reconsider if the per-change files
  are used.

## Decisions (2026-12-17)

The maintainers asked for these points to be settled so the record can be built; they can be changed in review.

1. **The files stay after the merge.** They are the record the author declares of what was
   approved, evidence for the reviewer and not proof of who approved; deleting them would leave only the
   pull request on GitHub, which a repository moved to another host loses.
2. **A case that is not an automated test** ends with `(manual)`, says who checks it and how, and needs no test
   naming it. The reviewer checks it was done.
3. **The check only reports at first.** Every C3 change of this repository would fail on the day it starts blocking,
   including the ones that build it. It blocks once the maintainers switch it on, with the `strict` input of its
   action (`.github/actions/cases`). Proposed before switching it on (the architecture review of the build):
   - a few real C3 pull requests have used it, and its false findings are noted;
   - `docs/cases/` has a specific code owner;
   - the list of test files is settled for the repository's languages (open point 3 below);
   - what a later pull request that edits an approved case is compared with is decided (open point 4);
   - `strict` is set in the workflow, which only the code owner of `/.github/` can change.

### The case file

- `docs/cases/<YYYY-MM-DD>-<short-name>.md`: the name matches `\d{4}-\d{2}-\d{2}-[a-z0-9-]+`.
- Two lines near the top: `Change-Class: C3` and `Approved by: <handle or role>, <YYYY-MM-DD>`. A placeholder left in
  angle brackets counts as missing. The check does not compare the dates.
- A `## Cases` section, and optionally `## Added after approval` after it (headings in any letter case).
- A case is a line that starts with its number, a dot and a space (`3. `). Lines below it indented by at least two
  spaces belong to it; a scenario goes there, as `Scenario: ...`. `(manual)` ends the case's text.
- Numbers start at 1 and run on across both sections, with no gap and no repeat. A case is never renumbered: one that
  is no longer wanted is struck through (`~~...~~`), keeps its number and needs no test.

### How a test names a case

- The text `case: <file name without .md>#<number>` anywhere on a line, in any comment syntax:
  `# case: 2026-12-17-scan-exceptions#3`. One line may name several cases; several tests may name one case.
- Only test files count: the same list as the protected tests check (`DEFAULT_TEST_PATTERNS` in
  `scripts/check_protected_tests.py`). A name in a document does not cover a case.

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
| a case file deleted or renamed (test files naming the old name are then reported by the row above) | no |

The first version is the file at the merge base when it exists there, otherwise the one the pull request's first commit
that adds it holds. Cases are compared by number, their text with blanks collapsed. A case file added in a pull
request with no C3 commit is checked all the same, `Change-Class:` line included, whatever class it names. The C3 floor of [ADR 0012](0012-policy-source.md) makes a change to
`/.github/` or `AGENTS.md` C3: it needs a case file too, intended, since such a change steers agents or checks.
