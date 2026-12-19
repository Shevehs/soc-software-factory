# 0014. A change record for each pull request, written by CI

Status: proposed (2026-12-19). Nothing is built.
It starts to settle what [ADR 0011](0011-target-architecture.md) leaves open in "Still open" item 5: where approval
records and the audit trail are kept. The idea comes from the research note
[open-factory-spec](../research/open-factory-spec.md), section "A third source".

## Context

After a pull request merges, the facts that say how it was checked are spread over places that do not last or do not
agree:

| Fact | Where it is today | Problem |
| --- | --- | --- |
| Who asked, with which tool and level, which class | commit trailers | the author's declaration |
| Which paths were touched, and the class they require | recomputed on each run from `scripts/policy.json` and `.factory/policy.json` | not kept; the policy can change after |
| Which checks ran, and their result | the Actions log | kept for a limited time, set by the repository |
| Who approved, and which commit they approved | the pull request page | an approval of an earlier commit looks the same as one of the last |
| The approved test cases (C3) | the conversation; [ADR 0010](0010-validated-test-cases.md) proposes a file | not built |

An audit, or an incident review a year later, has nothing to read but a log that has expired. The pilot review also
needs one thing it cannot get now: how often each class and level really merged, and with how many approvals.

A record the author's machine writes is only a claim: the author can edit it, and so can anything running there.
So the record is built by CI from git and from GitHub, never from a file the pull request brings.

## Decision

**One JSON file per pull request, `change-record.json`, built by a script in CI, kept as a workflow artifact.**

1. **When it is built.** On the pull request, for each push, so a reviewer can read it before approving; and once more
   when the pull request merges (the `push` to the default branch), which is the record that counts, since only then
   are the approvals final. The merge record finds its pull request through
   `GET /repos/{owner}/{repo}/commits/{sha}/pulls`.
2. **What it holds** (version 1, all read by the script, none taken from the pull request description):

   | Field | Source |
   | --- | --- |
   | `version`, `repository`, `pull_request`, `base`, `head`, `merge_commit` | git and the event |
   | `commits[]`: sha, `factory_assisted` (tool, level or `none`), `change_class`, `ticket` | the trailers, parsed by the code of `check_trailers.py` |
   | `declared_class` (highest) and `minimum_class` with the paths that set it | the policy files **as of the base commit** |
   | `paths[]` | `git diff --name-only` |
   | `checks[]`: name, conclusion, the commit it ran on | the check runs of the head commit |
   | `approvals[]`: handle, state, the commit approved, `stale` when it is not the head, time | the pull request reviews |
   | `approvals_required` and `approvals_counted` by class | the ruleset and the rule of the [agent contract](../agent-contract.md), including a recorded exception such as ADR 0012's |
   | `cases_file`, `cases_hash` | when ADR 0010 is built |

3. **Each item says what it could establish**, with `ok`, `failed`, `not_applicable` or `inconclusive`. A check that
   did not run, an API that did not answer, or a policy file that could not be read is `inconclusive`, never `ok`.
4. **Metadata only.** No diff, no prompt, no commit message other than its trailers, no log. Handles appear as they do
   in git history and on the pull request. Nothing from the agent's session is recorded.
5. **It reports, it does not block.** The first version fails no pull request. It makes the facts readable; a check
   that fails on them (for example "C3 with fewer approvals than required") is a later decision, and ADR 0012
   already sets what this repository's exception is.
6. **Where it is kept.** The workflow artifact is the first home, because it needs nothing new. It expires. Two
   options for a durable copy are left open below.

**Permissions.** The job adds `pull-requests: read` and `checks: read` to the `contents: read` the workflow has. Reading the ruleset
may need more; to try. It writes nothing to the repository, to the pull request or to the issues.

**Code.** A script `scripts/change_record.py`, standard library only, run as `python3 -I` like the other checks. It
reads the trailer and policy rules through the same code as `check_trailers.py`, so the record and the check cannot
disagree on what a class is. How a script run with `-I` shares code with a copied sibling is to settle with ADR 0012's
copying of scripts into repositories.

## Build order

1. The builder on a local range, with no network: fields from git and the policy files, and the status per item.
   Tests build a throwaway repository, as the existing tests do, and compare the file to the expected one.
2. The GitHub part (checks, reviews, ruleset), behind a small client that tests replace with recorded answers.
3. The step in this repository's own workflow (dogfooding), then the composite action for repositories, copied or
   pinned as the others are ([ADR 0012](0012-policy-source.md)).
4. `soc-factory doctor` reports a repository whose workflow does not write the record.

## What it does not do

- It does not prove who did the work or at which level: the trailers stay declarations. It makes a disagreement
  between a declaration and what CI can see easier to spot, nothing more.
- It does not tell a person's approval from an agent's, for the reason given in ADR 0012.
- It is not signed. Anyone who can change the workflow can change what it writes, and a change to the workflow is C3
  (a code owner of `/.github/` must approve). It is a record for review, not evidence against a hostile maintainer.
- It claims no compliance with a framework. Tools of this kind cite SOC 2 and ISO 27001 controls for such a record;
  whether this one would satisfy an auditor is for an auditor to say.
- It records no session. What the agent ran or was refused is a separate question (the guard keeps no record today),
  and recording it has its own cost: prompts and tool output are sensitive.

## Still open (maintainers)

1. **A durable copy.** (a) A pull request artifact: GitHub's public preview of 2026-12-15 attaches a document to a pull
   request, tied to a commit, through `PUT /repos/{owner}/{repo}/pulls/{n}/artifacts/{name}`; it is a preview, so its
   interface may change and not every plan has it. (b) A signed attestation of the file, or a copy in a repository or
   storage that the pull requests of the code repository cannot write. Which, if any, and who may read it.
2. **Retention.** How long a record is kept, and who may delete one.
3. **Whether the second version fails.** Which findings (a stale approval on the head, fewer approvals than the class
   needs, a declared level above what the class allows) stop a merge, and which only show.
4. **Squash merges.** The merge commit carries one set of trailers; the record keeps those of every commit of the
   pull request. Whether the record should also be linked from the merge commit message.
5. **Forks.** A pull request from a fork gets a read-only token and no access to secrets; the record for it may be
   `inconclusive` on the approvals. Accept that, or build it in a separate workflow that reads the event.
6. **The first reader.** The pilot review (counts by class and level) or a security reviewer before approving. The
   first decides which fields come first.
