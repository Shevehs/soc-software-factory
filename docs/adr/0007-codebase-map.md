# ADR 0007: A map of the codebase for coding agents

Status: proposed. Nothing is built. Tests of two maps on six repositories (below) do not support building one.

## Context

The factory is installed in existing repositories, some of them large. Before it can plan a change, an agent has to
find the files the change affects. Searching and reading costs tokens and time, and a missed file makes a wrong plan.

## Proposal

A map in three layers, each added only if the one before is not enough.

| Layer | Holds | Kept current by |
| --- | --- | --- |
| 1. Written map: short, committed, linked from `AGENTS.md` | areas, entry points, what is sensitive, how each part is tested | a skill drafts it, the team reviews it; CI fails when a path in it does not exist |
| 2. Generated index | files, definitions, imports | built on demand, never committed |
| 3. Code graph tool, optional | callers and the reach of a change | only where 1 and 2 are not enough; an outside asset, so listed in the registry (rule 7) |

`plan-change` reads the map first, names the files the change affects and updates the map when a change moves things.
A large repository is mapped area by area as people work there.

A check can tell that a path still exists, not that the description is still true: the reviewer does that.

## Rejected for now

- **A graph tool in every repository:** it changes agent settings and adds a dependency before the need is shown.
- **A generated map committed to the repository:** it goes stale between runs or adds noise to every pull request.

## Test before building

Question: does a written map make the planning step cheaper or more complete?

- **Repository:** [mandiant/capa](https://github.com/mandiant/capa) (Apache-2.0, Python).
- **Requests:** recent changes already merged there that touched several source files. The request given to the agent is
  the change's own description; the files it changed are the expected answer. Recent changes limit what a model may
  remember from training.
- **Arms:** no map; layer 1, drafted once by an agent from a commit older than every request.
- **Runs:** each request several times per arm, planning only, with reading and searching tools.
- **Measured:** share of the changed source files that the plan names (recall), share of the named files that were
  changed (precision), tokens, cost and number of steps.
- **Layer 1 is worth building** if it raises recall or cuts tokens by a clear margin without lowering the other.

A third arm with a graph tool needs installing a third-party package and is not part of this first test.

## Tests, 2026-12-13

Six repositories of 18,000 to 671,000 lines, 31 merged changes, three runs without a map and with each of two maps: 279 planning runs.
The full method, every request and the figures are in the [test note](../research/codebase-map-test.md).

| All requests | No map | Map |
| --- | --- | --- |
| Changed files that the plan named (recall) | 72% | 69% |
| Named files that were changed (precision) | 78% | 73% |
| Tokens per plan | 78k | 95k |

The test was then widened beyond the plan above: five more repositories, and a second map. That map is a form of
layer 2 (one generated entry per source file with its definitions and co-changed files) with a description written by a
model, and without imports or callers. It gave 69% recall, 73% precision and 78k tokens.

**Result:** by the rule above, applied to both, neither the written overview nor this form of index is worth building: no
gain in recall and no clear saving. A call graph was not tested. Without a map the agent
still missed on average more than one changed file in four, so the need stands; these answers to it do not.

## Open questions

- Who reviews the map of a repository with no clear owner per area.
- What raises recall on large repositories: a call graph, a planning instruction or a second agent. Each to be tested first.
- Whether layer 2 is a tool we write or one we take from the registry.
