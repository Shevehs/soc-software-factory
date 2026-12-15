# ADR 0010: Keep the validated test cases in the repository

Status: proposed. Nothing is built.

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
- A CI check reads the pull request's commits, not only its final content. It fails when:
  - a commit carries `Change-Class: C3` and the pull request adds no case file;
  - a case has no test that names it, or a test names a number the file does not have.
- It reports, without failing, a case present in the file's first version that was removed or reworded later.
- A case added after the approval, such as a stricter test, goes under "Added after approval", with no approver.

A changed case is legitimate when the person agrees to it. That is why this one only reports: the report brings the
change to the reviewer, who accepts or refuses it in their review.

Only C3 changes need the file.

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

## To decide (maintainers)

1. Whether the files are kept or removed after the merge.
2. Cases that are not automated tests (a manual check): how they are marked so the CI check accepts them.
3. Whether the two failing conditions block from the start, or only report at first.
