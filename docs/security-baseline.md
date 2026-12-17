# Security baseline: what is enforced today

The eight rules are listed in the
[README](../README.md#the-socle-eight-security-rules). What follows assumes the standard level with the ruleset
applied: GitHub does not enforce rulesets on a private repository of a free account, `--level starter` leaves out the
rule 4 check, and `--no-ci` runs nothing.

| Rule | Mechanism | State |
| --- | --- | --- |
| 2. Agent never approves or merges | Ruleset applied by `github-setup` | checked on a test repository: merge blocked without a second approver. A bot that is itself a code owner could still approve: keep agent identities out of CODEOWNERS |
| 3. Secrets detected before the commit | optional pre-commit hook (`soc-factory hook install`) | **partial**: voluntary, per clone, can be skipped |
| 3. Secrets and invisible Unicode on every PR | `secrets`, `unicode` actions | run on GitHub, failing cases checked |
| 3. Dependencies and SAST on every PR | `deps` (OSV-Scanner), `sast` (Bandit) | on by default at the standard level; `sast` reads Python only |
| 4. Existing tests change only with their owners | CODEOWNERS plus the ruleset's code-owner review; `protected-tests` checks a specific owner exists at the base revision | run on GitHub, failing case checked |
| 6 and 8. No D3 (background agent) or D4 (scheduled loop) on C3 (sensitive); trailers on commits | `trailers` action (`require: "true"` in the installed workflow), with the minimum class of the paths touched ([ADR 0012](adr/0012-policy-source.md)) | run on GitHub, rule 6 case checked |
| 5. Sandbox, command approval, restricted network, secret reads denied | Claude Code: [settings and a command guard](../harnesses/claude-code/README.md) installed in the repository (same partial protection of the guard and against MCP merges as Copilot, see the [agent contract](agent-contract.md)); Copilot: a [command guard](../harnesses/copilot/README.md) that also refuses secret files to its file tools and, as a partial protection, the common shell writes to the guard and its settings and GitHub MCP merges, approvals and writes to `main`; no sandbox, not tried with Copilot; Codex: planned; Genie Code: settings listed | **partial**: a developer can loosen them; managed settings lock part of them |
| 1. No production data in agent context | policy, covered by the settings above | **planned** |
| 7. Approved registry for skills, sub-agents, MCP servers | factory assets: review of the pull request that changes them; third-party ones: `assets/STATUS.md` | **partial**: relies on the reviewer; nothing checks what a repository adds itself |

Details and known limits of each check: [guardrails/github/README.md](../guardrails/github/README.md).
