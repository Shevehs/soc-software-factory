# assets

Reusable assets of the development harness: skills, sub-agents, templates.
Each skill is one folder around its `SKILL.md`, installed unchanged for every coding agent (Claude Code, Codex,
GitHub Copilot) in the place that agent reads; what differs per agent is in [harnesses/](../harnesses/). Databricks
Genie Code gets `AGENTS.md` only. Language profiles (`profiles/`, today Python) add a lint configuration, a
`Makefile`, a starter project and the files they protect.
Third-party skills, sub-agents and MCP servers are recorded in the registry: [STATUS.md](STATUS.md).
