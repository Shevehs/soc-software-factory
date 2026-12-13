# Asset registry

Path: Candidate (new or changed: security review or trial missing) -> Experimental (security review + trial on 3 to 5
cases including a refusal) -> Proven (2+ teams, documented observation) -> Standard (validated by the cross-team group) -> Retired.

| Asset | Type | Status | Evidence | Teams |
| --- | --- | --- | --- | --- |
| `factory` | skill | Candidate | none yet: trial and security review pending | none |
| `plan-change` | skill | Candidate | [trial](skills/plan-change/TRIAL.md); security review pending | none |

The table is written by `python3 scripts/registry.py` from the skill folders and their `review.json`: do not edit it.
Run it after adding, changing or removing a skill; a test fails when it is out of date. A changed skill returns to
`Candidate`. After a review and a trial, edit the skill's `review.json` (status, reviewer, date, evidence) and run it
again. `factory-setup`, used only in a clone of this repository, is not registered yet.
