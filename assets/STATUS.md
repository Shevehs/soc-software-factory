# Asset registry

Path: Experimental (security review + trial on 3 to 5 cases including a refusal) -> Proven (2+ teams, documented
observation) -> Standard (validated by the cross-team group) -> Retired.

| Asset | Type | Status | Evidence | Teams |
| --- | --- | --- | --- | --- |
| `factory` | skill | Experimental | trial and security review: pending | none |
| `plan-change` | skill | Experimental | [trial](skills/plan-change/TRIAL.md); security review: pending, in its pull request | none |

Every skill the installer ships must have a row here: a test fails without it. `factory-setup`, used only in a clone
of this repository, is not registered yet.
