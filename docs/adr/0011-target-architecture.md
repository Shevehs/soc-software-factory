# 0011. Target architecture

Status: accepted (2026-12-14). A target: most of it is not built, and delivery is not decided.

![Target architecture](../target-architecture.svg)

## Context

The factory had no picture of where it is going. An outside review proposed six layers: a control plane with a
dashboard, a policy engine, agent execution, verification, knowledge, evaluation. It drew components, and did not show
what can stop a bad change. The factory already sorts its controls by that: enforced, guarded, asked
([lifecycle](../lifecycle.md)).

## Decision

**Two planes. The execution plane cannot change the control plane.**

**A. Control plane: decides and applies.**

- **Policy, one source:** change classes, delegation levels, permissions, approval, the minimum class set by the files
  a change touches, exceptions. The settings, checks and documents are generated from it.
- **`soc-factory`:** installs and updates it in each repository (`init`, `update`, `sync`, `verify`, `doctor`).
- **Workflow coordinator:** deterministic, runs D3 (background agent) and D4 (scheduled loop) work within the policy.

**Execution plane.**

- **B. Agent execution.** The roles (specification, planning, implementation, review, security, testing) are carried
  by skills and sub-agents, not by separate agents: they ask, nothing more. Under them, a **harness layer**, one per
  coding tool (Claude Code, Copilot, Codex, Genie Code): one [agent contract](../agent-contract.md) for all, a guard
  and a sandbox, settings locked by an administrator. It stops actions on the agent's machine; it stays guarded, not
  enforced: an agent determined or tricked can still work around a guard, which is why the merge is blocked elsewhere.
- **C. Engineering and verification.** CI checks and the ruleset, the same for every tool: secrets, tests, trailers,
  protected tests, dependency and code scans, the minimum class, two reviewers for C3 (sensitive). They block the
  merge. **Delivery** (SBOM, provenance, deployment) is not decided.

**A person reviews and merges, never the agent.**

**D. Knowledge and assets:** the SOC semantic layer, skills, templates, profiles, the approved registry of third-party
skills and MCP servers.

**E. Evaluation and evidence:** the bench, approval records, the checks that ran, an audit trail, delivery metrics.

What it serves: detection engineering, SOC automation, security integrations, threat intelligence, security tooling.

## Where it stands

| Part | Today |
| --- | --- |
| Policy, one source | the rules are spread over documents, scripts and settings; the trailer rules and the paths that raise the class are in `scripts/policy.json` and `.factory/policy.json` ([ADR 0012](0012-policy-source.md)) |
| `soc-factory` | built; `doctor` warns when the dependency and code scans are off |
| Workflow coordinator | [design only](../factory-lane.md); its order is unchanged: threat model and agent identity first, after the pilot review |
| Roles | specification: `specify-change`; planning: `plan-change`; review: the `review-change` sub-agent; security: `check-dependency`, `fix-finding`, `crypto-inventory`; implementation and testing: nothing of their own |
| Harness layer | Claude Code: guard and sandbox; Copilot: guard; Codex: planned; Genie Code: `AGENTS.md` only |
| CI and ruleset | secrets, Unicode, trailers, protected tests, Python tests and lint; scans commented out (they need GitHub Advanced Security on a private repository); the class is what the author declares, at least the minimum of the paths touched ([ADR 0012](0012-policy-source.md)); the C3 second reviewer is not required |
| Knowledge | the factory's assets; the registry of third-party assets is empty; the semantic layer is planned |
| Evidence | the `review-change` bench, run by hand; for C3, the approved cases kept in `docs/cases/`, as the author declares them ([ADR 0010](0010-validated-test-cases.md)) |

## Left out

- **A dashboard:** it belongs to a product, not to the factory ([ADR 0009](0009-cryptography-inventory.md)).
- **One agent per role:** the roles stay in skills and sub-agents.
- **Other code hosting platforms** and paid tiers.

## Still open (maintainers)

Whether each part belongs is decided; how to build it is not:

1. The format of the policy source, and what is generated from it first (format settled by ADR 0012).
2. Which paths raise the class of a change (settled by ADR 0012).
3. How to require the second C3 reviewer: the ruleset counts approvals for every change alike.
4. Which open-source scanners run where GitHub Advanced Security is not available.
5. Where approval records and the audit trail are kept (ADR 0010 keeps the C3 cases in the repository).
6. How agents are evaluated beyond the bench.
7. Whether delivery is the factory's job.
