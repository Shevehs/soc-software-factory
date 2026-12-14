# 0008. Autonomy: where a coding agent stops

Status: accepted (2026-12-14). Nothing described here is built.

## Context

The factory says what an agent must not do, and little about how far it may go on its own. Today it can stop for a
specification, then a plan, then each new dependency, then permission prompts of the tool, and nothing says what to do
while it waits. Guardrails that only add stops get switched off.

This is about a developer working with an agent, D2 (supervised agent): **the developer is in the session, sees what
runs and can stop it.** With nobody there it is D3 (background agent), which security rule 6 forbids on C3 (sensitive);
D3 and D4 (scheduled loop) stay [design only](../factory-lane.md).

## Decision

**The agent works freely on its own branch, and stops where an action reaches other people, is hard to undo, or changes
what was agreed.**

| Class | Stops before code | Then, without asking |
| --- | --- | --- |
| C1 (minor) | none | edit, commit, push its branch, open the pull request |
| C2 (standard) | one: specification and plan together | the same |
| C3 (sensitive) | one: specification, plan and test cases together | the same |

A need too vague to plan still gets its questions first, all at once.

**Without asking:** read the repository; after the approval above, run its tests and linter **inside a sandbox** (they
run code, the agent's own included), fix its own failures, add a test case stricter than those approved (and say so).

**Always a stop:** a push that changes a workflow, a git hook or anything CI runs; a new or upgraded dependency, unless
the approved plan named it with its `check-dependency` result; a change of scope; removing, weakening
or changing an existing or approved test; anything outside the repository and its branch (a message, a ticket, a
deployment, a cloud resource).

**Never, approval or not:** approve or merge; push to the default branch; read secrets; change its own guard or
settings; edit a check, the CI workflow or `.factory/` to make a check pass; silence a finding; weaken a test; use
production data.

**When blocked,** note what is needed, carry on with everything that does not depend on it, and ask once, with the
choices. **Give up** after three attempts at the same failure: report, do not work around the check.

**Hand back,** in the pull request: what was done, what was run and its result, what was not checked, what was decided
without asking.

## What it relies on

Fewer stops move the control to the pull request. It holds only if:

| Condition | Claude Code | Copilot | Codex, Genie Code |
| --- | --- | --- | --- |
| The default branch is protected by an enforced ruleset, with code owners | repository setting | repository setting | repository setting |
| CI checks are installed and required | factory | factory | factory |
| The command guard is installed (agent contract) | factory, partial | factory, partial, not tried | none |
| The shell is sandboxed | factory, loosenable | not configured | not configured |

A push publishes what it holds, and CI runs the branch's code before anyone reads it. `git push` also runs outside
Claude Code's sandbox, repository hooks included. So pushing without asking further assumes that no workflow running on
a branch or pull request has secrets to give away.

So the table of stops would apply to Claude Code; to Copilot only once its guard has been tried and a sandbox set; not to
Codex or Genie Code. Where a condition is missing, or the agent cannot tell (`soc-factory doctor --repo` reports the
ruleset), it keeps asking before it runs code without a sandbox and before it pushes. A private repository on a free
GitHub account has no enforced ruleset.

## Consequences

- `plan-change` and `specify-change` ask once instead of twice, and `plan-change` lets a stricter test through.
- The Claude Code settings would list the commands that run without a prompt (tests, linter, git on a branch). Which
  prompts a sandboxed command still raises has to be measured first.
- A person reviews larger, finished changes instead of following each step. A wrong plan costs more.
- The agent chooses the class, nothing checks it against the files touched, and C1 (minor) has no stop: a wrong class
  goes unnoticed until review.
- The ruleset does not require the second reviewer of C3 (sensitive).
- Nothing checks that the result matches the specification: today only the reviewer does.

## Decided with this record

- The agent pushes its branch and opens the pull request without asking, where the conditions above hold.
- C3 (sensitive), the default for security-team code, has one stop before code, where the team requires the second
  reviewer.

## To decide (maintainers)

1. Security rule 5 asks for command approval, and leaves open from which level: does a sandbox replace approval at D2
   (supervised agent)?
2. A limit on time or cost per task? No figure is proposed: none has been measured.
3. Is this still D2 (supervised agent) when the developer only watches? If not, C3 (sensitive) keeps a stop per step.
