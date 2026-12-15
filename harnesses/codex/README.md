# harnesses/codex

`soc-factory init --harness codex` installs what does not depend on the agent, and the skills:

| Installed | Not installed yet |
| --- | --- |
| `AGENTS.md`, which Codex reads | a command guard |
| the six skills, in `.agents/skills/` | sandbox and approval settings |
| the CI checks and the pull request template | the `review-change` sub-agent |

So on Codex every rule is an instruction until the pull request checks run. The factory installs no command guard for it.
Set Codex's own sandbox and approval settings yourself. The Codex configuration is planned. Nothing was tried with Codex
beyond installing the files.
