# Open Factory Spec (Warp) — comparison with this repository's factory design

> Research note, 2026-12-12. Subject: <https://github.com/warpdotdev/open-factory-spec> (branch `main`, spec v0.1).
> Dated state of the art: re-verify before drawing a decision from it.
> Checked 2026-12-14: the repository is now at spec v0.2.0 (4 commits), with v0.1 kept as a historical snapshot. The
> re-read this note asks for at v0.2 is due; the claims below describe v0.1.

## Method and quality of evidence

- Read through two web-fetch passes on 2026-12-12, so **second-hand**: the spec files were summarised by a
  sub-agent, not read line by line by the author of this note. Exact field names and constraints below come
  from those summaries; check the primary files before relying on any of them.
- Read: `README.md` (rendered), `SPEC.md`, `docs/{factory,blueprints,workers,runners,automations,webhooks,skills,scorers,benchmarks}.md`, all nine files of `schemas/`.
- Not read: the external examples repository (`warp-factory-examples`), the LICENSE text, code of conduct and security policy files.
- The commit SHA of `main` was not captured. The repository had 2 commits and no release at reading time.
  [to do] Pin the SHA when the spec is re-read.
- Statuses: **stated** = in the pages read; INFERRED = deduced by this note.

## What it is

An open, declarative specification (MIT) for describing a "software factory" as version-controlled
Markdown and YAML: factory definition, workers (one foreman plus specialists), blueprints (staged workflow
with transitions and human gates), runners (sandbox definitions), automations (event, webhook or cron
triggers), webhooks, skills, scorers (LLM-as-a-judge) and benchmarks. Initially maintained by Warp, whose
product implements it; wider governance is announced "over time" without a date. Maturity: v0.1.

## Concept mapping

| Open Factory Spec | This repository | Comment |
| --- | --- | --- |
| `factory.yaml` | [Factory lane](../factory-lane.md) design (no execution) | Same idea, one declarative root. |
| Foreman + specialist workers | Sub-agents in `assets/agents/` | Judging agents here are read-only; the spec has per-worker `spawnableBy` instead. |
| Blueprint stages | The 8 stages of the referential | Spec example: triage, spec, implement, handoff. Ours is routed by change class. |
| Gate (human pause) | Human gates, steps 2, 3 and 6 | See "Gaps": no approver identity or record. |
| Runner | Sandbox of rule 5 | OS, image, shape, setup commands, optional computer use. |
| `networkPolicy` | Rule 5, restricted network | Allow/deny lists of hosts; empty object denies all non-platform egress. |
| Secrets by name | Rules 1 and 3, no long-lived keys | Values never in the factory files; harness auth from a secret name or the environment. |
| Cloud identity federation (GCP WIF, AWS role) | "No long-lived model key" addition (Perplexity analysis) | Matches the short-lived identity direction. |
| Scorers + benchmarks | Bench (chantier 7), asset trial of 3 to 5 cases | Spec pins starting repositories to 40-hex commit SHAs. |
| Skills (`SKILL.md`) | `assets/skills/` | Spec has no schema, version or provenance for skills. |
| Automations (cron, events) | D4 scheduled loops | Spec has no class or level limit on automations. |

## What is worth taking

1. **Declarative layout with a strict schema.** Core objects use `additionalProperties: false`, extensions are
   `x-` prefixed, duplicate YAML keys are rejected, field-level rules live in JSON Schema. Good model for
   validating our asset front matter in CI.
2. **Secret values never in repository files**, only names; enforced by convention in the spec. A CI check
   can enforce it for ours.
3. **Pinned starting points for benchmarks** (exact commit SHA per task) for reproducibility, as the bench needs.
4. **Judge separate from producer.** Scorer defaults are separate from production worker defaults; scorers
   map labels to scores with a pass threshold and a sampling rate. The labels are free: at least two, each scored 0
   to 1; `approve`, `insufficient_evidence`, `block` is only the example in `docs/scorers.md` (checked 2026-12-14).
   A three-label shape with an "insufficient evidence" case fits the `revue-securite` idea of publishing
   only verified blockers.
5. **Network deny-by-default expressed as data** (`networkPolicy`), reviewable in a PR.
6. **Inheritance rules written down**: factory defaults, then worker, then automation; lists and maps replace,
   not merge; `model` and `harness` exclusive. Checked 2026-12-14: true of v0.1; v0.2.0 adds factory-level `hooks`,
   always appended after the worker's own, and a later commit adds `extends`, under which `harness` merges field by
   field and `model` replaces the base's `harness`. The rule for `secrets` and `mcpServers` is unchanged.

## Gaps against this repository's needs

| Gap | Why it matters here |
| --- | --- |
| No change class (C1–C3) and no delegation level (D0–D4) | Rule 6 (no D3/D4 on C3) and "the agent never merges" cannot be expressed or checked. |
| Transitions are natural language, judged by the orchestrating worker | This is irritant I4 of `irritants-frameworks.md` (protocol compliance left to the LLM). Not acceptable for C3 gates. |
| Gate has no approver identity, timestamp or artifact hash | Irritant I2: approvals must be attributable to an identified human. |
| No audit, logging or retention requirement | Nothing to trace who approved or what a worker did. |
| Skills: no version, provenance, trust level | Rule 7 (approved registry, pinned versions, security review) has no counterpart; a worker-scoped skill silently overrides a factory-wide one of the same name. |
| Scorer and benchmark methodology is thin | No trial count, aggregation, judge repeat or seed. Ours plans about 25 tasks, three runs each, seeded traps. |
| Trigger providers, event names and filters are runtime-defined | Portability across runtimes is limited. |
| Replace-not-merge inheritance on `secrets` and `mcpServers` | INFERRED: a worker or automation that declares the list replaces the inherited one, so it can widen access without a visible diff against the default. Needs a policy check. |
| Webhook header rule (no credential-bearing delivery header) is documented, not schema-enforced | Stated by the agent report. |

## Implications [proposal, not validated by the maintainers]

1. **Use as a reference, not a dependency**, consistent with the choice, not recorded in an ADR, of no dependency on an existing
   framework (OpenSpec being a reference for the bench).
2. **For the factory lane (design only, no execution)**, use its vocabulary as a comparison grid for the threat
   model and the executor definitions, and add what it lacks: change class and delegation level on every
   automation, deterministic transitions, gates recording identity, timestamp and artifact hash.
3. **CI checks that would apply to any declarative factory definition**, ours or imported:
   - an automation with a cron trigger is C1 only (D4), and no D3/D4 unit targets C3 (rule 6);
   - no secret value, only names (rule 3);
   - `networkPolicy` present on every runner and worker (rule 5);
   - MCP servers and skills from the approved registry, versions pinned (rule 7);
   - no inherited-list override of `secrets` or `mcpServers` without a reviewer from the security owners.
4. **Do not copy its benchmark model**; keep ours (pinned SHAs, repeated runs, seeded traps) and take only the SHA pinning.
5. **Re-read at v0.2 or when governance opens.** The project is vendor-led and 2 commits old.

## Open questions [ouvert]

- Should the factory lane be import/export compatible with this spec, or only inspired by it?
- Should our asset front matter (status, change class, delegation level) get a JSON Schema validated in CI?
  This would reuse the schema-first practice above.
- Is a runtime-agnostic definition a goal at all, given that the factory lane is one loop in one non-sensitive repository?
