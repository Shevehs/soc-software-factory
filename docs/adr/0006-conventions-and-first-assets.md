# 0006. Conventions, and a first set of skills and sub-agents

Status: accepted. Steps 1 to 3 (conventions, `plan-change`, `review-change` for Claude Code and Copilot) are built, and `check-dependency` since.

## Context

A repository set up by the factory gets safety rules: work on a branch, never merge, commit trailers, change classes.
It gets no naming conventions (the "Conventions and documents" part of `AGENTS.md` is a TODO), no skill for the daily
work of a change (the installed skill manages the factory itself) and no sub-agent. So each agent names branches,
writes titles and checks its work its own way, and the C2 and C3 rules ("plan approved before code", "tests validated
before code") rest on a table that nothing walks the agent through.

## Decision

Conventions first, because the skills and sub-agents rely on them.

### 1. Conventions, written in the installed `AGENTS.md`

| Subject | Convention | Example |
| --- | --- | --- |
| Branch | `<type>/<short-description>`, lower case, hyphens; the ticket first when there is one, in its own case | `feat/ABC-123-alert-dedup` |
| Commit and pull request title | `<type>: <what changes>`, imperative, under 72 characters | `fix: keep the ruleset's bypass list` |
| Types | `feat`, `fix`, `docs`, `test`, `ci`, `refactor`, `chore` | |
| Pull request | one change; the description says what was run | |
| End of a task | the agent says what it skipped or did not check | |

These are defaults, for a team that has none; the types are those listed and the ticket is optional. A team writes
its own conventions into `AGENTS.md` by hand, and `update` does not overwrite an edited
file. Where a team already has conventions, the installed `AGENTS.md` carries theirs: the factory mirrors the team, not the reverse.

They guide; nothing enforces them. A check in CI can follow once teams have used them.

### 2. Two skills

| Skill | When | What it does | What it never does |
| --- | --- | --- | --- |
| `plan-change` | before writing code | proposes the change class, writes a short plan; for C3, the list of test cases; then waits for a person's yes | starts the code without that yes on C2 or C3 |
| `check-dependency` | before adding a dependency | says whether it is needed, then checks that the name exists in the package index, is not a look-alike, its licence and its pinned version | adds it by itself |

Added later: `specify-change`, for a vague need, before `plan-change` (it takes over the planned `rediger-spec`).

`plan-change` covers the planned `classer-changement`; `check-dependency` is the planned
`verifier-dependance`.

### 3. One sub-agent

`review-change`: read-only, run before the pull request. It reads the diff for correctness, tests and security, and
reports only findings it has verified, each with its file and line, and for a blocker how to see it. It never edits, approves or
merges. Its tool list holds reading tools only, so that the coding agent enforces "read-only" rather than the
instructions asking for it; it therefore runs no command: the calling agent passes it the diff, which it
has to take as complete, and "verified" means checked against the code. Where an
agent cannot limit a sub-agent's tools, the guide of that agent says so. Its verdict is advice: CI and the code
owners remain the controls. It takes the place of the planned
`revue-securite`; [ADR 0003](0003-find-prove-fix-review.md) can later add a test that demonstrates each finding.

Accepted risk: `review-change` works from the branch it reviews. The branch supplies the sub-agent's own file and
`AGENTS.md`, which Claude Code also loads into its context through `CLAUDE.md` (seen when it is run with `--agent`; not
checked when the main agent delegates). A change can therefore rewrite the rules it is reviewed with. The instructions
ask the reviewer to report changes to agent instructions that loosen a control, which nothing enforces. The control is
`CODEOWNERS`, and it acts at merge, not at this review: only where the install named code owners, and only once the
ruleset requires their approval. Its lines for those files name the security owners at any depth.

### 4. How assets come in

- One source per asset in `assets/`, a thin adapter per coding agent, installed by `init` and `update` like the other
  files. Genie Code does not load skills from a repository by default: it gets the conventions only.
- The factory's own assets are approved by the review of the pull request that adds or changes them (rule 7); they
  carry no status. A trial is good practice (`plan-change` keeps its results beside it), not a gate.
  [The registry](../../assets/STATUS.md) is for what comes from outside: third-party skills, sub-agents, MCP servers.
- Installed skills and sub-agents belong to the security owners in `CODEOWNERS`, like the other adapter files; a
  sub-agent kept outside those folders needs its own line.

## Relation to earlier decisions

[ADR 0002](0002-install-as-a-cli.md) has `init` install the files and one skill per chosen agent. This
record adds two skills and one sub-agent to what is installed; the rest of ADR 0002 stands.

## Order of work

1. The conventions in the `AGENTS.md` template. Existing installs receive them at their next `update`; an edited
   `AGENTS.md` gets a `.factory-new` copy to merge.
2. `plan-change`.
3. `review-change`, for Claude Code first; Copilot now gets the same file; how Codex defines sub-agents is to be checked.
4. `check-dependency`.

A later step, not part of this record: a hook that refuses code changes until a person has approved the plan, so that
the C2 and C3 rules do not rest on instructions alone. AI-DLC
[does this](https://github.com/awslabs/aidlc-workflows/blob/main/docs/guide/13-customization.md) (documentation read,
not tried).

## To decide

- Whether `init` should later read a team's existing conventions from the repository.
- Whether CI should check titles later, and whether it then blocks or warns.
- English names for the assets, replacing the French ones planned so far (settled: every asset has an English name).
- Where the trial cases of an asset come from (`review-change` has its own in `bench/review_change/`).

## Alternatives considered

- **Take a public rule or skill pack as it is**: quick, but not reviewed, and some run code in every session.
- **Enforce the conventions in CI from the start**: certain, but it blocks teams over names they have not agreed on.
- **One agent that plans, codes and reviews**: fewer files, but the reviewer then judges its own work.

## Consequences

- Changes look alike within a team, and a reviewer knows what was and was not checked.
- More installed files to review, version and keep working in each coding agent.
- Skills and sub-agents are instructions, not controls: an agent can ignore them.
