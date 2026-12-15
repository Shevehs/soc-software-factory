# 0012. The policy source: format, where each part lives, who can change it

Status: proposed (2026-12-14). Built so far: the shared file, `scripts/policy.json`, with the
shared minimum paths, and the repository's `.factory/policy.json`, both read by the trailer check.
It settles what [ADR 0011](0011-target-architecture.md) leaves open on the policy.

## Context

The rules of the factory are spread over documents, scripts and settings. The allowed pairs of delegation level and
change class sit in `scripts/check_trailers.py`; the coming checks need more: the paths that raise the class of a
change, and the paths that need a second reviewer.

ADR 0011 says the execution plane cannot change the control plane. That holds only as far as a pull request cannot
edit the rules it is checked against. The change class a commit declares is written by its author: the checks treat
it as untrusted input.

Where the trailer check runs today (the pre-commit hook does not run it, only the Unicode scan):

| Where | What it runs |
| --- | --- |
| CI, default install (copies, `--vendor`) | a copy in the repository, `.github/scripts/check_trailers.py` and `policy.json` |
| CI, installed with `--pinned-actions` | the factory's own, at the commit the workflow pins (`.github/actions/trailers`); the factory repository must be reachable from the repository's Actions |

(Corrected 2026-12-14: this table first gave the pinned commit as the default.)

## Decision

**Two files, JSON, each with a version.** JSON because the checks run as plain `python3 -I` scripts, copied into
repositories by default (`--vendor`), and read it with the standard library.

1. **Shared rules, `scripts/policy.json`, in the factory.** The same for every repository: the change classes, the
   delegation levels, which class each level may take, and the paths that are C3 in every repository: the files
   that steer agents and checks (`/.github/`, `/.factory/`, `/.claude/`, `/.agents/`, `AGENTS.md`, `CLAUDE.md`).
   The default install copies it next to the copied check, where only the code owner of `/.github/` keeps a pull
   request from weakening it; with
   `--pinned-actions` CI reads it at the pinned commit, and a pull request can only move the pin. A repository's own file can
   only add to them. The file joins the scripts the installer copies, the files `doctor` wants a code owner for,
   and the package. A check that does not find it, or cannot read it, fails.
2. **Rules of the repository, `.factory/policy.json`, in each repository.** What only the team knows: the paths that
   raise a change to at least C2 or C3. It only adds to the shared paths. `soc-factory` installs it empty, listed in
   the lock file.

```json
{
  "policy_version": 1,
  "minimum_class": [
    {"paths": ["detections/**"], "class": "C3"},
    {"paths": ["src/**"], "class": "C2"}
  ]
}
```

Both entries are examples: product paths are the team's. (Amended 2026-12-14: the files that steer agents and
checks were first the starting entry of this file; a pull request could remove them, so they moved to the shared
file.)

**Reading the rules of the repository.**

- From the **base** commit of the pull request, never its head: a pull request that edits the file is checked
  against the version before it.
- Whether the file must exist is read from the lock file at the base. A base whose lock lists the file but does
  not have it fails; a pull request that deletes both is checked against the base, which still has them. A base
  without a lock file is not installed: no rules of the repository apply, the shared paths still do.
- The pull request that first adds the file has nothing to be checked against: its code owner's review is the only
  control, as for the first version of any check.
- The base is the pull request's own base, also for a pull request that targets another branch. The workflow runs
  on `pull_request` only: a merge queue is not supported.
- A file that does not parse, an unknown class, or an entry without a list of paths fails the check.

**What the paths mean.** A path list is a floor: a pull request that touches a listed path cannot declare a lower
class on any of its commits, and every commit declares one, `Factory-Assisted: none` included (amended
2026-12-14: `none` otherwise declares no class, which would let any commit step around the floor). A renamed
file counts under its old and its new path. The list is not a classifier: a
C3 change by its content, in a path nobody listed, is caught only by the reviewer.
[lifecycle.md](../lifecycle.md) says so.

**Patterns.** The CODEOWNERS dialect (`*`, `**`, a leading `/` anchors at the root, case-sensitive), already read
by `check_protected_tests.py`. Unlike CODEOWNERS, where the last match wins, a path that matches several entries
takes the highest class among them.

**What a pull request can still change.** The checker comes from the head of the pull request: the workflow file
there chooses the pinned factory commit, and with `--vendor` the copied check and shared file are head content. A
pull request can weaken them. What prevents it is the specific code owner of `/.github/`, which `doctor` already
checks, not this design. The C3 floor on `/.github/` does not help here: in the default install it comes from the
copied `policy.json`, which is head content too, so a pull request that empties it is checked against its own empty
list. `verify` reports a copy that no longer matches what was installed, but it is a local command, not run in CI.

**Versions.** Each file carries `policy_version`. The check accepts the version of the repository file it was built
for and the one before; it fails on any other and says which `soc-factory` to use. `doctor` will report a repository
file older than the command ships (planned; today it reports a file it cannot read). A test runs `soc-factory update` on a repository that has the previous version.

**What is generated from it, first.** Only the checks read it at first. The [agent contract](../agent-contract.md)
states the classes in a table and which class each level may take in one sentence; a test fails when either differs
from the shared file.

## The second reviewer for C3

Three ways were weighed: (a) a custom check that reads the reviews; (b) the security team as code owner of the
sensitive paths, with two approvals on every change; (c) a native GitHub rule for those paths only. The maintainer
chose (c). What GitHub has:

- A branch ruleset's conditions are branch names: paths appear only inside rules.
- The pull request rule has **required reviewers**: a team, the file patterns it must approve, a minimum number of
  approvals ([available rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)).
  Teams only, so **not on a repository of a personal account**, this one included until it moves to an
  organisation. The documentation read does not say whether it is generally available.
- Several rulesets can target the same branch; the strictest version of each rule applies. How that works for
  required reviewers is to try.

So (c) becomes a pull request rule naming the security team as required reviewer for the C3 paths of
`.factory/policy.json`. `github-setup` writes it from that file, and `doctor --repo` reports when the two differ,
since the policy can change after. It covers C3 by path only.

**Decision for this repository, until it moves to an organisation** (maintainer, 2026-12-14): a C3 change needs
the one approval the ruleset requires today, as any other change. The rule of the
[agent contract](../agent-contract.md), two reviewers for C3, stays; this repository does not meet it, and this is
the recorded exception. Repositories that install the factory in an organisation are not affected.

## What it does not do

- It does not prove which agent did the work, nor at which level: the trailers stay declarations.
- It does not tell a person's approval from an agent's: that needs each agent to have its own identity, which the
  design of the workflow coordinator (ADR 0011) is to settle.
- It has no exceptions yet: a path that must not raise the class is left out of the list.

## Still open (maintainers)

1. Whether the security team's approval also counts toward the general number of approvals, so that one person
   satisfies both. To try on a repository of the organisation.
2. A commit that declares C3 on a path not listed: accept that only the reviewer catches it, or have a check fail
   when the pull request has fewer approvals than C3 needs (option a).
3. Exceptions to the floor (ADR 0011 lists them): needed now, or once a team asks.
