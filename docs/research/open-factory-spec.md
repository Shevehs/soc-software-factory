# Open Factory Spec (Warp) — comparison with this repository's factory

> Research note, 2026-12-17. Subject: <https://github.com/warpdotdev/open-factory-spec>, spec **v0.2.0**, commit
> `b1eb020dfc8de1c475c6bfdc8d2a9b6274370785` (2026-12-14), the head of `main` on the day of reading.
> Dated state of the art: re-verify before drawing a decision from it.
> Replaces the note of 2026-12-12, which described v0.1 from summaries ("Corrections" below).

## Method and quality of evidence

- **First-hand.** The repository was cloned at the commit above and every file read line by line: `README.md`,
  `SPEC.md`, the nine component guides in `docs/`, the nine JSON Schemas in `schemas/`, `LICENSE`, and the history of
  its four commits (including the files the second commit deleted).
- Not read: the separate examples repository (`warp-factory-examples`), the Warp product documentation and blog posts
  the guides link to. Nothing was run against a Warp runtime.
- Claims about this repository were checked in its code on the same day (files named where they matter).
- Statuses: **stated** = in the files read; INFERRED = deduced by this note; [proposal] = not validated by the
  maintainers.

## What it is

A declarative file format (MIT, copyright Warp) for describing a "software factory" in a repository: one
`factory.yaml` (repositories, secret names, MCP servers, hooks, network policy, cloud identity federation,
integrations, defaults for workers and for scorers, and an optional **blueprint**), plus one directory per resource:

| Resource | Path | What it holds |
| --- | --- | --- |
| Worker | `workers/<name>/worker.md` | an agent: front matter (role, model or harness, runner, secrets, MCP servers, network policy, hooks, `spawnableBy`), body = system prompt. Exactly one `foreman`. |
| Blueprint | `factory.yaml` → `blueprint` | a graph of stages, natural-language transitions and human gates; stages may nest |
| Automation | `automations/<name>/automation.md` | triggers (forge or tracker event, webhook, UTC cron) and the prompt dispatched to a worker or a stage |
| Runner | `runners/<name>.yaml` | sandbox: OS, architecture, image, vCPU and memory, setup commands, optional computer use |
| Webhook | `webhooks/<name>.yaml` | inbound source: token, URL token or signature, secret by name, delivery-id header |
| Skill | `skills/**`, `workers/<name>/skills/**` | the open `SKILL.md` format; the worker's copy wins on a name clash |
| Scorer | `scorers/<slug>/scorer.md` | LLM-as-a-judge: labels scored 0 to 1, a passing score, a sampling rate; body = rubric |
| Benchmark | `benchmarks/<suite>/suite.yaml`, `tasks/<task>.yaml` | a matrix of model or harness variants over tasks pinned to 40-hex commit SHAs |

`SPEC.md` carries what JSON Schema cannot: layout, identity, inheritance, cross-file invariants and execution
semantics.

**Maturity (stated or seen in the history).** Four commits between 2026-12-09 and 2026-12-14, by three authors.
Governance is to open "over time", without a date. The README says that Warp's own
product "uses a separate runtime schema version" for its factory files: **the spec is not the format Warp runs.**

## What changed since v0.1

| Change | Commit | Effect |
| --- | --- | --- |
| Examples and the reference validator removed from the repository | `a2e08ab` | `scripts/validate.py` (311 lines: strict YAML loading with duplicate-key rejection, schema validation, cross-file checks) is gone; the examples moved to another repository and are "not validation fixtures for the public schemas". **No tool now checks the cross-file invariants of `SPEC.md`.** |
| `hooks` (portable hook sources) and `schemaVersion: "0.2.0"` | `cc7327b` | see "What is worth learning", item 1 |
| `extends` (shared, versioned workers and blueprints from Warp) | `b1eb020` | `warp/<name>@<selector>` with exact versions, ranges (`^1`) or `latest`; `params`, `staffing`, `gateOverrides` patch an imported graph |

## Concept mapping

| Open Factory Spec | This repository | Comment |
| --- | --- | --- |
| `factory.yaml` | the policy source ([ADR 0012](../adr/0012-policy-source.md)) and the [factory lane](../factory-lane.md) (design only) | Theirs describes what runs; ours describes what may merge. |
| Foreman + specialist workers (`workerRole`: triage, spec, implement, review, verify) | skills and sub-agents ([ADR 0011](../adr/0011-target-architecture.md): "one agent per role" left out) | Same roles; ours are instructions inside one agent, not separate runs. |
| Blueprint stages | the [eight lifecycle steps](../lifecycle.md), routed by change class | Their transitions are judged by the orchestrating model; ours are meant to be deterministic (irritant I4). |
| Gate | approval of the plan (steps 2-3) and of the pull request (step 6) | Neither records an approver for steps 2-3 ([ADR 0010](../adr/0010-validated-test-cases.md) proposes one). Ours at step 6 is a GitHub review, attributable. |
| `hooks` (with `strict`, `onAsk`) | the command guard ([`guardrails/agents/guard.py`](../../guardrails/agents/guard.py)) | Theirs fail closed by rule; ours fails open (item 1 below). |
| `networkPolicy` | rule 5; `sandbox.network.allowedDomains` in [Claude Code settings](../../harnesses/claude-code/settings.json) | Theirs allows all egress when omitted. Ours is a list for one tool. |
| Secrets by name; harness auth from a secret or the environment | rules 1 and 3; denied secret reads | Theirs is a convention the schema does not enforce (gaps). |
| Runner | sandbox of rule 5 | No counterpart to `setupCommands` or images: we run on the developer's machine. |
| Scorer | `review-change` grader (regular expressions, [`bench/review_change/run.py`](../../bench/review_change/run.py)) | Theirs is a model judging a model, in production, sampled; ours is deterministic, by hand. |
| Benchmark suite and tasks | [`bench/`](../../bench/README.md), 13 cases, 3 runs each | Theirs compares models and harnesses; ours compares instructions (`--agent`). |
| Automation (cron, events) | D4 (scheduled loop), D3 (background agent): design only | Theirs has no class or level limit. |
| `extends` shared components | `soc-factory init`/`update`/`upgrade` with a lock file and pinned commit | Theirs may float on a range; ours pins a commit and records it. |
| Path-derived identity | `test_skills_have_a_name_matching_their_folder` in `tests/test_factory.py` | Same rule, already tested here. |

## What is worth learning

Ordered by value to this repository.

1. **Fail-closed hook semantics (stated, `SPEC.md` "Hook sources and enforcement").** A runtime that cannot enforce a
   declared hook MUST refuse to start the run; a `strict` source that fails to load MUST stop the run; a hook that
   errors, times out or answers badly MUST deny the action; an "ask" nobody can answer MUST deny; an allow never
   overrides a deny; factory-level hooks are appended after the worker's and a worker cannot remove them.
   **Ours does the opposite on two points (checked):** `guard.py` returns 0 on any exception ("a broken guard must
   not stop all work", `main()`), and the installed hook command skips the guard when its file is missing
   (`[ ! -f "$f" ] || python3 -I "$f"`). For D2 (supervised agent) that is a deliberate trade, and the merge is
   blocked elsewhere; for the factory lane (D3, D4) nobody is there to notice, so it would not hold.
   [proposal] Write the fail mode down per level: open at D2 with a visible message (as today), closed from D3. Have
   `doctor` report a missing guard file.
2. **Strict core, open extensions (stated, `SPEC.md` §1, §3).** Unknown keys are rejected
   (`additionalProperties: false`), extensions live under `x-` keys, duplicate YAML keys are rejected, and every tree
   declares the schema version it was written for. **Ours (checked):** `check_trailers.py` checks `policy_version`
   and the types of the keys it uses, but ignores unknown keys, and `json.load` keeps the last of two duplicate keys
   without a word. Reading `.factory/policy.json` from the base commit limits the harm (a pull request cannot use it
   against its own check), so this is hardening, not a hole.
   [proposal] Reject duplicate keys (`object_pairs_hook`, standard library) and unknown top-level keys in both policy
   files; keep the `x-` convention for team additions. A JSON Schema for the policy files and the skill front matter
   would also give editors completion, but needs no dependency in the checks themselves.
3. **Inheritance written as rules (stated, `SPEC.md` §4).** Each field says whether it inherits, clears or
   replaces; `null` and `[]` mean different things. Ours is simpler and already safer: the repository file can only
   add to the shared one (ADR 0012). [proposal] Copy the habit, not the rules: one short section stating how the
   shared policy, the repository policy and the harness settings combine, with "only adds" as the rule.
4. **Benchmark matrix (stated, `docs/benchmarks.md`).** A suite names configurations (model or harness per worker) and
   runs the same tasks under each; tasks carry a `successCriteria` and pin their starting commits. Our bench can swap
   the instructions (`--agent`) but not the model, and does not write down which model and which factory commit
   produced a result. [proposal] Add `--model` to `run.py` and print the model ID and the factory commit with the
   results, so a change of model (the most frequent outside change) can be measured before it is adopted.
5. **A grader must be able to fail (stated, `SPEC.md` §5.7).** Every scorer needs at least one label below the passing
   score and one at or above it. Same idea as `tests/test_bench.py` ("the grader can fail"); confirms the practice.
   Their three-label example (`approve`, `insufficient_evidence`, `block`) fits the `review-change` habit of saying
   what was not checked.
6. **Judge settings separate from producer settings (stated, `SPEC.md` §4).** Scorers do not inherit the workers'
   model. Worth keeping if the evaluation layer (ADR 0011, part E) ever uses a model as a judge.
7. **Permissions narrowed per role (stated, `docs/workers.md`).** Each worker can carry its own secrets, MCP servers
   and network policy. Our `review-change` already narrows its tools (`Read, Grep, Glob`); the idea matters for the
   factory lane's executors, where each role would get its own identity.
8. **The workflow as data (stated, `docs/blueprints.md`).** A stage graph with gates is a readable way to write the
   lifecycle per class. [proposal] If the workflow coordinator (ADR 0011) is built, express the routing by class in
   the policy source in this shape, but with transitions decided by the coordinator from facts (class, files
   touched, check results), never by a model.
9. **Authenticated intake (stated, `docs/webhooks.md`).** Signature or token, secret by name, a delivery-id header
   for idempotency, a header that must not be a credential. A checklist for the factory lane, if it takes events.

## Gaps against this repository's needs

| Gap (all checked in the files) | Why it matters here |
| --- | --- |
| No change class and no delegation level | Rule 6 (no D3 or D4 on C3) and "the agent never merges" cannot be expressed. |
| Transitions are natural language, and the README says the foreman "can still adapt if a request asks to skip a step" | Irritant I4: protocol compliance left to the model, by design. Not acceptable for C3 (sensitive). |
| A gate has `when`, `prompt`, `outputs` only: no approver, time or artifact hash | Irritant I2. |
| No audit, logging or retention requirement anywhere | Nothing records who approved or what a worker did. |
| `networkPolicy` omitted or `null` allows all egress; only `{}` denies | Default allow. Rule 5 wants restricted by default. |
| "Secret values never in files" is a sentence, not a schema rule: `mcpServers` entries take literal `headers` and `env` strings | The usual place for a bearer token is allowed by the schema. A check would have to scan for it. |
| `extends` accepts ranges and `latest`; the runtime picks the newest release that fits | Shared prompts and workers change under a factory without a commit. Rule 7 asks for pinned versions. (Hooks are, rightly, not inherited from a shared worker.) |
| Lists and maps (`secrets`, `mcpServers`) replace the inherited ones | A worker or automation can widen access by declaring its own list; nothing marks the widening. Ours only adds. |
| Skills: no version, provenance or trust level; the worker-scoped copy silently wins | Rule 7 has no counterpart. |
| No shipped validator since `a2e08ab`; cross-file invariants and the `deliveryIdHeader` rule are prose only | Conformance cannot be tested. |
| Trigger providers, events and filters are runtime-defined; hook formats and events too | Portability is limited to the file layout. |
| Benchmark and scorer methodology: no trial count, repeats, seed or aggregation; the correctness judge is a built-in model | Ours runs each case three times and passes only if all match deterministic patterns. |
| `runners/*.setupCommands`, MCP `command`, hook paths: code from the factory files runs in the sandbox | For us, any such file would be C3 by path (as `/.claude/` and `/.github/` are). |

## What not to borrow

- **The format as a dependency or a target.** Vendor-led, four commits, and not even the format Warp's product
  accepts. Import or export compatibility would tie us to a moving schema for no user.
- **Natural-language transitions and gates without identity** (I2, I4).
- **Floating shared components** (`^1`, `latest`): our installer's pinned commit and lock file are the better model.
- **A foreman and one agent per role**: ADR 0011 keeps roles in skills and sub-agents.
- **LLM-as-a-judge in production with sampling**, for now: it sends transcripts to a judge model (rule 1, irritant I10)
  and measures with a model what the bench measures with patterns. Reconsider for part E of ADR 0011 only.
- **Copying text or schemas** without keeping Warp's MIT notice. Taking ideas needs nothing.

## Proposals, by effort [proposal, not validated by the maintainers]

| # | Proposal | Effort | Touches |
| --- | --- | --- | --- |
| 1 | `doctor` reports a missing or unreadable guard file | small | `src/soc_factory/diagnostics/doctor.py` |
| 2 | Policy files: reject duplicate keys and unknown top-level keys; `x-` for team additions | small | `scripts/check_trailers.py` (C3: under the factory's checks) |
| 3 | Bench: `--model`, and print model ID and factory commit with results | small | `bench/review_change/run.py` |
| 4 | Write the guard's fail mode per delegation level in the agent contract; closed from D3 | decision, then small | `docs/agent-contract.md`, `guard.py` |
| 5 | One section on how the policy layers combine ("only adds") | small | ADR 0012 or `docs/security-baseline.md` |
| 6 | For the factory lane design: stage graph as data, deterministic transitions, gates with approver, time and artifact hash; per-role permissions; authenticated intake; deny-by-default egress | design | `docs/factory-lane.md` |

## Open questions (maintainers)

- Should the guard fail closed at some level, and which (proposal 4)?
- Is a JSON Schema for the policy files and skill front matter wanted, given the checks must stay standard-library
  only?
- Does the bench aim to compare models, or only instructions?
- The questions of the previous note stay open: import or export compatibility (this note recommends no), and whether
  a runtime-agnostic definition is a goal for a one-loop factory lane.

## Corrections to the note of 2026-12-12

- Read first-hand now; the commit is pinned (the earlier note asked for both).
- v0.1 shipped a validator (`scripts/validate.py`) and examples; the earlier note did not mention them. Both left the
  repository in `a2e08ab`.
- The `deliveryIdHeader` rule, given then from an agent's report, is confirmed: it is in the field's description and
  in `SPEC.md` §5.6, and not enforced by the schema.
- New in this note: the README's statement that Warp's runtime uses a separate schema version; literal `headers` and
  `env` in MCP entries; default-allow egress; floating `extends`; and the hook rules, compared with our guard.
