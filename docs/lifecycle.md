# The lifecycle the factory covers

The factory's assets target a generic eight-step process for a change made with a coding agent. The agent produces, a
person approves, the harness sets limits. This page says what the factory has for each step **today**. It does not add
rules: the rules are the [security baseline](security-baseline.md).

## Not every change takes eight steps

| Change class | Steps | Human review |
| --- | --- | --- |
| C1 minor | 1, then 4 to 8 | one reviewer |
| C2 standard | all eight, with a short specification and plan | one reviewer; plan approved before code |
| C3 sensitive | all eight, with a formal specification | two reviewers, one in security; tests validated before code |

## Status

| Status | Meaning |
| --- | --- |
| Enforced | blocks the merge, if the GitHub ruleset is applied |
| Guarded | blocks on the agent's machine; a developer can loosen it |
| Asked | an instruction the agent can ignore |
| None | the factory has nothing for it yet |

## Where each step stands

| Step | What it means | What the factory has | Status | Missing |
| --- | --- | --- | --- | --- |
| 1. Frame | split the need, give it a change class | [`plan-change`](../assets/skills/plan-change/SKILL.md) states the class | Asked | the class is not checked against the files touched |
| 2. Specify | clarify, write verifiable acceptance criteria | nothing dedicated | None | a specification skill or template |
| 3. Plan | design, tasks, approval before any code | [`plan-change`](../assets/skills/plan-change/SKILL.md): plan, C3 test cases, your yes | Asked | no record of who approved |
| 4. Implement | small increments in a sandbox, with proof | [command guard and sandbox](../harnesses/claude-code/README.md); [`review-change`](../assets/agents/review-change.md) before the pull request | Guarded (guard), Asked (review) | no sandbox outside Claude Code |
| 5. Verify | tests, scans, without a person | [secrets, Unicode, trailers, protected tests, lint (Python profile)](../guardrails/github/README.md) | Enforced | the project's tests are not run; dependency and code scans are off by default |
| 6. Review | a person checks the change against the need and merges | [ruleset](../guardrails/github/rulesets/default-branch.json) and `CODEOWNERS`; [pull request template](../assets/templates/pull_request_template.md) | Enforced (approval) | the second reviewer of C3 is not required by the ruleset |
| 7. Deliver | release notes, deployment with a way back | nothing | None | all of it |
| 8. Operate and learn | triage incidents, feed lessons back into the context | nothing | None | all of it |

Coverage differs by coding agent: see [harnesses](../harnesses/). Genie Code gets no skill. GitHub does not enforce
rulesets on a private repository of a free account: "Enforced" then only reports. Copilot's parts have not been tried with Copilot.
Change this page in the pull request that changes what it describes.
