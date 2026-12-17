# 0008. Autonomy: where a coding agent stops

Status: accepted (2026-12-14), amended 2026-12-17 (how the specification is read, below). None of the new behaviour
is built.

## Context

The factory says what an agent must not do, and little about how far it may go on its own. Today it can stop for a
specification, then a plan, then at permission prompts of the tool, and nothing says what work may go on while it waits.
Guardrails that only add stops get switched off.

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
| C3 (sensitive) | one: specification, plan and test cases together | the same where the team requires the second reviewer; otherwise it also stops before it pushes |

Where the agent cannot tell whether the second reviewer is required, it stops before it pushes a C3 (sensitive) change.

A need too vague to plan still gets its questions first, all at once.

**How the specification is read** (amended 2026-12-17, decided by the maintainer). A long read gets approved by habit,
which is what the stops are meant to prevent, so the "one" stop in the table can become two:

- `AGENTS.md` says once, for the team, whether the specification is shown with the plan (the default) or approved on
  its own before the plan is written (two stops every time). The agent does not ask each time; a person may ask for the
  other way in a request.
- With the plan, the specification opens it with at most five scenarios (WHEN / THEN). Scenarios count the decisions
  a person reads; lines would count only the wording. For C3 (sensitive), the test cases shown at the same stop are
  not counted.
- Under the default, the specification is approved on its own, before the plan is written, only when it has more than
  five scenarios or the agent had to fill real gaps after its questions.
- Five is a starting figure, not a measured one: it is revisited once teams have used it.
- A plan that is too long to read at once is a sign the change should be split.

**Without asking:** read the repository; after the approval above, or at once for C1 (minor), which has none, run its
tests and linter **inside a sandbox** (they run code, the agent's own included), fix its own failures, add a test case
stricter than those approved (and say so).

**Always a stop:** a push that changes a workflow, an action, a check script, a git hook or what decides what CI
installs (adding or upgrading a dependency the approved plan named, as below, is not one); a change to what steers an
agent (`AGENTS.md`, `CLAUDE.md`, a skill, a sub-agent) that the approved plan did not name; a new or upgraded
dependency, unless the approved plan named it with its `check-dependency` result; a commit or push whose git hook runs
the project's tests or scripts (the factory's own checks, unchanged, are not those); a change of scope; removing,
weakening or changing an existing or approved test; anything outside the repository and its branch (a message, a
ticket, a deployment, a cloud resource).

**Never, approval or not:** approve or merge; push to the default branch; read secrets; change its own guard or
settings itself; change the ruleset or the repository's settings; edit a check, the CI workflow or `.factory/` to make
a check pass; silence a finding; weaken a test to make a check pass; use production data.

Running `soc-factory update` after a yes is not the agent changing them: the command installs the factory's version of
the files and leaves locally modified ones alone, with a `.factory-new` copy that a person merges. The same holds for
`soc-factory github-setup --apply` after a yes: it applies the factory's ruleset, not one the agent wrote.

**When blocked,** note what is needed, carry on with everything that does not depend on it, and ask once, with the
choices. **Give up** after three attempts at the same failure: report, do not work around the check.

**Hand back,** in the pull request: what was done, what was run and its result, what was not checked, what was decided
without asking.

## What it relies on

Fewer stops move the control to the pull request. It holds only if:

| Condition | Claude Code | Copilot | Codex, Genie Code |
| --- | --- | --- | --- |
| The default branch has an enforced ruleset, with code owners, that the agent's account cannot bypass or change | repository setting | repository setting | repository setting |
| CI checks are installed and required | factory | factory | factory |
| The command guard is installed | factory, partial | factory, partial, not tried | none |
| The shell is sandboxed | factory, loosenable | not configured | not configured |
| No workflow run on a branch or pull request has secrets to give away | repository setting | repository setting | repository setting |

A push publishes what it holds, and CI runs the branch's code before anyone reads it. `git push` also runs outside
Claude Code's sandbox, repository hooks included. Hence the last row.

Claude Code's documentation says its sandbox "isn't a security boundary" (checked 2026-12-14): it narrows what a
command reaches, and since v2.1.341 hides common credential folders from sandboxed commands by default (the Read tool
and unsandboxed retries still reach them), but it does not replace the other rows.

So the table of stops would apply to Claude Code; to Copilot only once its guard has been tried and a sandbox set; not to
Codex or Genie Code. Where a condition is missing, or the agent cannot tell (`soc-factory doctor --repo` reports the
ruleset; only an administrator sees who can bypass it), it keeps asking before it runs code without a sandbox and before
it pushes. A private repository on a free GitHub account has no enforced ruleset.

## Consequences

- `plan-change` and `specify-change` ask once instead of twice, and `plan-change` lets a stricter test through.
- `check-dependency` asks for its own yes before the plan: it would put its result in the plan instead.
- The `soc-factory` skill still asks for a yes before it pushes, opens a pull request or runs tests; this record does
  not change it yet. Its setup step can also let the agent merge a `.factory-new` settings or guard file, which "never"
  forbids: the skill has to leave those to a person.
- The Claude Code settings would list the commands that run without a prompt (tests, linter, git on a branch). Which
  prompts a sandboxed command still raises has to be measured first.
- A person reviews larger, finished changes instead of following each step. A wrong plan costs more.
- A push and a pull request reach other people before anyone has reviewed them: on a public repository, a committed
  secret or internal data is published at once, and the pre-commit hook is optional.
- The agent chooses the class, and C1 (minor) has no stop: a wrong class goes unnoticed until review, except on the
  paths of a minimum class, which the trailer check enforces since [ADR 0012](0012-policy-source.md).
- The ruleset does not require the second reviewer of C3 (sensitive).
- Nothing checks that the result matches the specification: today only the reviewer does.
- (Note, 2026-12-15: Netflix reports that asking owners to approve each new access ended with approval by habit and an
  allowlist that only grew, which supports keeping the stops few and tied to the class. This is one company's
  account, not checked by us:
  [Isolating, observing and controlling AI agents](https://netflixtechblog.com/isolating-observing-and-controlling-ai-agents-c8f6e4c505e7).)

## Decided with this record

These hold subject to questions 1 and 3 below. A later record answers them, and can add stops.

- The agent pushes its branch and opens the pull request without asking, where the conditions above hold.
- C3 (sensitive), the default for security-team code, has one stop before code where the team requires the second
  reviewer; otherwise it also stops before it pushes.

## To decide (maintainers)

1. Security rule 5 asks for command approval, and leaves open from which level: does a sandbox replace approval at D2
   (supervised agent)?
2. A limit on time or cost per task? No figure is proposed: none has been measured.
3. Is this still D2 (supervised agent) when the developer only watches? If not, C3 (sensitive) keeps a stop per step.
4. Should the factory say that an agent holds no deploy credentials and acts under an identity of its own, not the
   developer's? Today nothing says so, and the `Factory-Assisted` trailer records who helped, not who acted. Agent
   identity is still design work (see [ADR 0012](0012-policy-source.md) and `docs/factory-lane.md`).
