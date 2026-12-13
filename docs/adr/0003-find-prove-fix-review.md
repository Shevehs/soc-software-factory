# 0003. A review team that finds a bug, demonstrates it with a test, then proposes a fix

Status: proposed. Nothing described here is built.

## Context

A review by a single agent reports plausible findings that may be wrong, and a person has to sort them out. Anthropic's
cookbooks show a pipeline where a finding only counts once a test demonstrates it, and where code, not the agent that
wrote the test, decides whether the demonstration holds
([Managed Agents](https://platform.claude.com/cookbook/managed-agents-cma-review-pull-requests),
[Agent SDK](https://platform.claude.com/cookbook/claude-agent-sdk-pr-review-crew-pr-review-crew)). That matches the
principle of the factory: what must hold is checked outside the agent. The cookbooks were read, not run.

## Decision

An **optional** asset, not part of the security baseline: three roles and one judge.

| Step | Who | Limit |
|---|---|---|
| Find | a sub-agent, on the diff of a branch | writes findings only |
| Prove | another sub-agent writes a test for one finding | the judge decides |
| Fix | a third sub-agent proposes a patch for a demonstrated finding | the judge decides |
| Decide | a person | whether it is a defect, and whether to take the patch |

The agents never approve, merge, commit or push. Those limits rest on the harness permissions and prompts, not on the
judge. A test or patch that a person commits carries the trailers
`Factory-Assisted: <tool>/D2` and `Change-Class` (rule 8).

### The judge is a script

Standard library only, no model. It compares the **merge base** with the branch, in clean copies, twice each, runs the
tests **without network access or secrets and unable to write outside those copies**, and writes the verdict report itself, so that no agent words it.

- A **behaviour change is demonstrated** when the proof test is loaded and passes on the merge base, and is loaded and
  fails on the branch, by an assertion or by an exception raised by the code under review, with the same result on both
  runs. An error while loading the test itself does not count.
- This shows that behaviour changed, not that it is a defect: an intended change passes the rule too. A person decides.
- A fix is **accepted** as a proposal when the proof passes, the tests of the merge base still pass (those that already
  fail there are reported and left aside), the tests the branch adds get no new failure, and the patch changes only files that the branch already changes, and none
  of: tests and their support files, CI, `CODEOWNERS`, `.factory/`, build or linter configuration, agent instructions.
  A patch can still special-case the inputs of the proof: a person reads it.
- Anything else is reported as not demonstrated. Such a finding can still be listed, marked as such.

**The judge does not resist hostile code or tests.** A test can read the sources or detect which copy it is in, and the
code under review runs in the process that reports the result.

This covers behaviour that worked on the merge base. New code is out of scope at first: the cookbooks handle it with a
control test, which can be added later.

### Where it runs

- On the developer's workstation, as a skill and sub-agents, at delegation level D2. No hosted agent service.
- One common core, thin adapters for Claude Code, Codex and Copilot (`assets/`).
- The agent session starts from a checkout of the merge base, or outside the repository, never in a checkout of the
  branch under review: an agent opened there loads that branch's instructions, settings and hooks before any rule of
  ours applies. The branch (code, comments, description) is read as material to examine, never as instructions.
- The judge runs branch code and agent-written tests. Running them without network or secrets, with writes confined to
  the copies, is required from the first version, not left to the agent's own sandbox (rule 5), which does not cover a separate script. How to isolate
  on macOS, Linux and Windows is to be decided; where it cannot be done, the judge refuses to run.

## Order of work

After the steps of [ADR 0002](0002-install-as-a-cli.md).

1. The judge script, its isolation, and its tests, including cases where it must refuse.
2. The skill and sub-agents for one coding agent.
3. A trial on 3 to 5 cases including a refusal; the injected defects of the planned test bench can serve. Approval is
   the pull request's review ([ADR 0006](0006-conventions-and-first-assets.md), rule 7).
4. The other coding agents.

An unattended version on pull requests is **not** part of this decision: it would be delegation level D3, excluded on C3
changes (rule 6, and security-team code is C3 by default). It belongs to the [factory lane](../factory-lane.md), for
C1 and C2 changes, if it is ever wanted.

A later extension applies the same loop to detection rules: show on **synthetic** events that a rule misses a case,
then fix it. It depends on the planned semantic layer.

## To decide

- Which coding agent comes first.
- Test frameworks supported at first (the Python profile is the obvious start).
- How the judge isolates test runs on each operating system.
- Where results go: a local report, or a comment on the pull request.
- A budget per run.
- How it relates to the `review-change` sub-agent, which took the place of the planned `revue-securite`
  ([ADR 0006](0006-conventions-and-first-assets.md)).

## Alternatives considered

- **Adopt a cookbook as it is**: tied to one vendor; one variant runs on a hosted service that receives the code, the
  other needs Linux for its sandbox. According to the Agent SDK page, the full application can let low-risk changes
  merge without an approver, which socle rule 2 forbids.
- **One review agent without proof**: cheaper, and leaves all the sorting to people.
- **Static analysis only**: repeatable, but it does not check the intent of a change. It stays a complement.

## Consequences

- Fewer findings to sort: each demonstrated one comes with a test a person can read and keep.
- Many security and design defects cannot be shown by such a test: the team complements human review, it does not
  replace it.
- The result helps a person review; it is not a control, and nothing is blocked or let through on its word.
