## What and why

<!-- What changes, and the reason. Link the ticket if there is one. -->

## Change class and delegation

- Change class: C1 (minor) / C2 (standard) / C3 (sensitive); security-team code is C3 (sensitive) by default
- Delegation level used: D0 (completion) / D1 (assistant) / D2 (supervised agent) / D3 (background agent) / D4 (scheduled loop) / none
- [ ] Every commit carries `Factory-Assisted` (`none` if no agent), and `Change-Class` when an agent helped

## Checks

- [ ] Tests added or updated; existing tests changed only with their owners' agreement
- [ ] No production data, secrets or customer data in code, tests, logs or this description
- [ ] C2 (standard): plan approved before code. C3 (sensitive): tests validated before code, one reviewer qualified in security

## Notes for the reviewer

<!-- Risky areas, what the agent did, what you verified yourself. -->
