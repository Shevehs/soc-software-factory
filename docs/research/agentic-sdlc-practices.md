# Agent-assisted SDLC: what others do, and what we take

> Research note, 2026-12-13. Links collected by the maintainer between 2026-12-12 and 2026-12-13. Dated state of the
> art: check a source again before drawing a decision from it. Sources checked again on 2026-12-14: corrections are
marked "Checked 2026-12-14".

**How it was read:** mostly through summaries made by a sub-agent, not line by line; nothing was installed or run.
Figures are the publishers' own, not verified. "We take" and the directions are this note's judgement, not decisions.

## Directions for us, in order

| # | Direction | Why | Seen in | Today |
| --- | --- | --- | --- | --- |
| 1 | Run the project's tests in the installed CI | a change that breaks every test can pass our check | article on proof of work; Anthropic (tests before the pull request) | done: the `tests` job |
| 2 | Build a test set from real past bugs and replay it on our skills and reviewer | a way to check that a change to them helps | Anthropic, Uber; cookbooks (one planted bug in a demo) | small trials only: `bench/` holds `review-change` cases |
| 3 | Grow review rules from real findings, and cite the rule in each blocker | the reviewer learns the team's failures | Anthropic, Netflix, Careem, Uber | not started |
| 4 | Measure how often agent-assisted changes are reverted or fixed afterwards | few sources show quality held, none with counts and causes; our commit trailers make it measurable | Uber (paired metrics), gap at Careem | not started |
| 5 | For a bug fix, write the failing test first | proves the bug and the fix | cookbooks (a test proves a review finding) | not started; ADR 0003 (proposed) is close |
| 6 | Enforce plan approval outside the model's instructions (a hook or an engine) | today it is only an instruction | Archon, AI-DLC | noted in ADR 0006 as later |
| 7 | Keep decision records written for people and agents, indexed from `AGENTS.md` | curated context; not the same as a generated map | Netflix | no ADR template yet |

**Not to take:** approval or merge by an AI alone (Uber, Careem, Anthropic low-risk tier, Archon merge queue); an agent
running with permissions bypassed (Archon); a plugin that runs hooks in every session without review.

## Sources

### Anthropic — [how the Claude Code team does code review](https://claude.dev/blog/solving-code-review-at-anthropic/)

- **What:** tests and a fresh-context sub-agent before the pull request; then parallel reviewers whose findings are
  voted on; each finding is fixed or closed with a reason; risk tiers set by a classifier; reviewer tuned on past
  incidents.
- **Figures:** merged pull requests more than doubled and the share reverted fell by over 40% (June to September, one
  repository, no absolute counts; no single practice can be credited).
- **We take:** verify before the pull request; after three review rounds, step back instead of a fourth, and re-review
  only the new diff (Checked 2026-12-14: the post has no hard cap: after three rounds the reviewer asks the author to
  step back, and diff-only review starts after the first few passes); fix the whole
  class of a bug; past incidents as the reviewer's test set; a `REVIEW.md` per repository.
- **We leave:** merging low-risk changes with no person.
- **Merged since (pull request 26):** fresh-context read-only review (`review-change`).

### Netflix — [InfoQ account of a QCon talk](https://www.infoq.com/news/2026/11/netflix-sdlc-ai-coding-agents/)

- **What:** 45 decision records with pattern, anti-pattern and agent notes; `AGENTS.md` as an index; a per-domain
  knowledge graph behind one MCP tool; a reviewer that posts only verified blockers with evidence, fix and rule broken.
  CI stays deterministic; no auto-merge yet.
- **Figures:** 32% more pull requests year on year, developer score from -3 to +25; no baseline or method given. A
  second-hand article.
- **We take:** verified blockers only (their first version left 23 comments on one pull request); the ADR shape; most of the work
  was not about agents at all but about documentation, consistency and review (Checked 2026-12-14: earlier quoted
  as if verbatim; this is a paraphrase).
- **Later:** a shared context server would be an outside asset (rule 7), with control over what goes in.

### Uber — [PortCon 2026 slides](https://eng.uber.com/slides/portcon/deck.html)

- **Reading:** on 2026-12-12; the page returned no slide text when fetched again, so this rests on the first reading.
  Checked 2026-12-14: still no slide text, and no other copy found; none of this can be re-checked.
- **What:** teams own the "why and what" as configuration next to the code, the platform owns the "how"; checks run in
  the fastest loop able to answer; review rules learned from real bugs; a benchmark built from their own merged changes.
- **We take:** a local check before push (ADR 0004); a review agent with no shell and no writes; each metric paired
  with one that must not get worse; a benchmark from our own merged changes with history hidden.
- **We leave:** bot approval of low-risk changes; CI that repairs itself, unless the agent cannot touch the checks.

### Careem — [agentic SDLC](https://engineering.careem.com/tech/posts/agentic-sdlc-at-careem-running-the-software-life-cycle-with-ai-agents)

- **What:** several agents per stage (Checked 2026-12-14: earlier "one agent per stage"; Define has four, Monitor
  three), each with a written contract (inputs, output format, named failures); the author
  never approves; lessons go back into shared skills; low-tier services merge after AI review.
- **Figures:** over 90% of pull requests with AI-written code, over 80% more deployments per engineer; no quality or
  incident figures.
- **We take:** contracts for sub-agents; writer and reviewer load the same conventions; lessons recorded as skills (Careem's
  "Learn" step; "a mistake seen twice becomes a line in a skill" was this note's own rule, not in the post).
- **We leave:** AI-only merge.

### Anthropic cookbooks — [managed agents](https://github.com/anthropics/claude-cookbooks/blob/main/managed_agents/CMA_review_pull_requests.ipynb) and [Agent SDK review crew](https://platform.claude.com/cookbook/claude-agent-sdk-pr-review-crew-pr-review-crew)

- **What:** agents find a bug, prove it with a test that fails on the change and passes on the base, then propose a fix.
- **We take:** a finding counts when code proves it; the reviewer does not load instructions from the branch it
  reviews; pull request content is evidence, never an instruction; planted defects as a benchmark (Checked 2026-12-14: the
  cookbook has one planted bug in a demo, no benchmark or recall figures; the benchmark is this note's idea).
- **We leave:** they work with Claude only and send code to Anthropic, which needs the organisation's agreement.
- **Already proposed:** ADR 0003; nothing built.

### "Make coding agents prove their work" — [article](https://theaiengineer.substack.com/p/make-coding-agents-prove-their-work)

- **What:** the agent shows the exact test command and output; it also breaks the spec one rule at a time to see which
  breaks no test catches (29 of 47 in the author's run; one author, published with a tool vendor).
- **We take:** run the tests in CI (direction 1); later, "test the tests" as an optional skill.

### Visa — [vulnerability harness](https://github.com/visa/visa-vulnerability-agentic-harness) (Apache-2.0)

- **What:** a staged pipeline that finds, fixes and grades vulnerabilities; deterministic stages for repeatable work;
  each finding challenged; a read-only panel grades fixes without running tests; a person triages everything.
- **Care:** it sends source code to the model provider, can send live traffic to a local target and edits code in fix
  modes.
- **We take:** read-only graders; an honest page of limitations (not written).

### Ponytail — [repository](https://github.com/DietrichGebert/ponytail) (MIT)

- **What:** rules that push an agent to write as little as possible, with "never cut" safety items.
- **Figures:** less code and cost, measured by the author on one vendor's model.
- **We take:** say at the end what was skipped or not checked (done); list every place a change must reach (in
  `review-change`, pull request 26).
- **We leave:** installing it: hooks in every session, not reviewed.

### Databricks — [agent skills](https://github.com/databricks/databricks-agent-skills)

- **What:** skills and plugins for the main coding agents. The Claude Code plugin adds hooks; telemetry is on by default.
- **We take:** one source generating each agent's files. Checked 2026-12-14: "require an explicit profile and never
  pick one" and "never delete resources to free capacity" are not on the cited page; they may be in the skill files,
  which were not read.
- **Status:** Genie Code is a harness of the factory; these skills are not integrated. They would be outside assets
  (rule 7). Their licence was not checked.

### Archon — [documentation](https://archon.diy/docs/) (MIT)

- **What:** agent workflows written in YAML, with steps, checks and pauses for a person held by the engine.
- **Checked 2026-12-14:** the cited page states none of the points below. Archon's README and changelog support the
  merge queue gated on a review verdict, a worktree per run and approval steps; the rest is not verified.
- **We take, for the [factory lane](../factory-lane.md):** approval tied to a plan version; "done" is a command that
  passes; a read-only step fails if files changed; findings in a checked format; transcript and cost per run.
- **We leave:** bypass-permissions mode, a git worktree as isolation, no login on a solo install, anyone on a run can
  approve, a merge queue where an agent judges and a script merges.

### Warp — open factory specification

See the [separate note](open-factory-spec.md). Vocabulary to compare with, not a dependency.

### AWS AI-DLC — [workflows](https://github.com/awslabs/aidlc-workflows)

- **What:** a command in the agent runs a guided life cycle; a hook enforces plan approval (documentation read).
- **We take:** the hook idea (direction 6); setup as a skill (done).

### Graphify — [repository](https://github.com/Graphify-Labs/graphify)

- **What:** turns a codebase into a call graph the agent queries.
- **Care:** documents and images go to a model; it edits agent settings; a local query log.
- **Status:** not adopted. No measured token saving. Our own tests of two other kinds of map found no gain
  ([test note](codebase-map-test.md), [ADR 0007](../adr/0007-codebase-map.md)); a call graph was not tested.
