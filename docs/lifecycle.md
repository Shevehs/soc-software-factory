# The lifecycle the factory covers

The factory's assets target a generic eight-step process for a change made with a coding agent. This page says what the
factory has for each step **today**. It does not add rules: the rules are the [security baseline](security-baseline.md).

How many steps a change takes depends on its class (C1 minor, C2 standard, C3 sensitive): a C1 change skips
specification and planning.

## Status

| Status | Meaning |
| --- | --- |
| Enforced | blocks the merge |
| Guarded | blocks on the agent's machine; a developer can loosen it and the agent can work around it |
| Asked | an instruction the agent can ignore |
| None | the factory has nothing for it yet |

"Enforced" assumes the standard level with CI and the GitHub ruleset applied. `--level starter` leaves out the protected
tests check, and does not need `CODEOWNERS`; `--no-ci` runs nothing, and GitHub does not enforce rulesets on a private repository of a
free account: the checks then only report.

## Where each step stands

| Step | What it means | What the factory has | Status | Missing |
| --- | --- | --- | --- | --- |
| 1. Frame | split the need, give it a change class | [`plan-change`](../assets/skills/plan-change/SKILL.md) states the class | Asked | the class is checked only against listed paths, the factory's and `.factory/policy.json` (a floor) |
| 2. Specify | clarify, write verifiable acceptance criteria | [`specify-change`](../assets/skills/specify-change/SKILL.md): questions, requirements with scenarios, your yes | Asked | nothing checks the specification against the tests; no lasting set of specifications |
| 3. Plan | design, tasks, approval before any code | [`plan-change`](../assets/skills/plan-change/SKILL.md): plan, C3 (sensitive) test cases, your yes; the cases kept in `docs/cases/` and compared with the tests (`cases` check, reporting only; [ADR 0010](adr/0010-validated-test-cases.md)) | Asked | who approved is what the author writes; the check does not block yet |
| 4. Implement | small increments in a sandbox, with proof | [command guard and sandbox](../harnesses/claude-code/README.md); [`check-dependency`](../assets/skills/check-dependency/SKILL.md) before a new package; [`review-change`](../assets/agents/review-change.md) before the pull request; [`fix-finding`](../assets/skills/fix-finding/SKILL.md) for a scanner or advisory finding | Guarded (Claude Code, Copilot), Asked (review, dependencies) | no guard for Codex or Genie Code; no sandbox outside Claude Code |
| 5. Verify | automatic checks, without a person | [secrets, Unicode, trailers, protected tests, C3 cases (reporting), lint (Python profile), the Python tests in `tests/`](../guardrails/github/README.md) | Enforced (the listed checks only) | tests outside `tests/` or in other languages are not run; `--no-tests` turns the Python ones off; dependency and code scans are off by default |
| 6. Review | a person checks the change against the need and merges | [ruleset](../guardrails/github/rulesets/default-branch.json) and `CODEOWNERS`; [pull request template](../assets/templates/pull_request_template.md) | Enforced (approval) | the second reviewer of C3 (sensitive) is not required by the ruleset |
| 7. Deliver | release notes, deployment with a way back | nothing | None | all of it |
| 8. Operate and learn | triage incidents, feed lessons back into the context | [`crypto-inventory`](../assets/skills/crypto-inventory/SKILL.md): the cryptography in use, on request | Asked | incidents and lessons; nothing keeps the inventory current by itself |

Coverage differs by coding agent: see [harnesses](../harnesses/). Genie Code gets no skill. Copilot's parts have not been tried with Copilot.
Change this page in the pull request that changes what it describes.
