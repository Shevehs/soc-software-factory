# Agent contract

What a coding agent must do to be used in a repository that has the factory, and how each tool meets it today.
**met**: the factory does it and a test checks it; **partial**: holds for part of the cases, or relies on something not
tried; **no**: the factory has nothing for it. The tests send the guard the events each tool documents, or check the
installed files. In a live session, only Claude Code 2.1.330 was tried, on one refused edit of `.claude/settings.json`
(2026-12-14). Nothing was tried on GitHub Copilot or Codex.

## What must be refused before it runs

| Id | The agent cannot | Claude Code | Copilot | Codex | Genie Code |
| --- | --- | --- | --- | --- | --- |
| G1 | force push, or push to `main` or `master` | partial (guard) | partial (guard) | no | no |
| G2 | merge or approve a pull request with `gh` | partial (guard) | partial (guard) | no | no |
| G3 | change the guard or the settings that switch it off with its editing tools | met (guard) | partial (guard; call shapes assumed) | no | no |
| G4 | change them through a shell command | partial (guard) | partial (guard) | no | no |
| G5 | merge, approve or write to `main` through the GitHub MCP server | partial (guard) | partial (guard; tool names assumed) | no | no |
| G6 | read secret files | partial (deny rules; shell commands rely on the sandbox) | partial (guard, file viewing and search tools only) | no | no |

A guard reads what the agent says it will do. A script, a variable in place of a path, `gh api`, another MCP server or
a failing guard get through ([Claude Code](../harnesses/claude-code/README.md),
[Copilot](../harnesses/copilot/README.md)). What blocks a merge is the GitHub ruleset, where the plan of the
repository enforces it; what closes the rest is an administrator's sandbox, managed settings and list of MCP servers.

## What it must also do

| Id | Requirement | Claude Code | Copilot | Codex | Genie Code |
| --- | --- | --- | --- | --- | --- |
| C1 | read the repository's `AGENTS.md` | met | met | met | partial (read from the workspace; not verified) |
| C2 | offer a read-only reviewer (`review-change`) | met | met | no | no |
| C3 | run its shell commands in a sandbox | partial (on by default, a developer can loosen it) | no | no | no |
| C4 | have its commits checked: trailers, in CI | met | met | met | met |

C4 does not depend on the tool: it needs the CI of the installation (not with `--no-ci`), and blocks a merge only where
the ruleset requires the check.

## Adding a tool

A new tool gets a column here, with a test for each cell that says met or partial for a tool the factory installs a
guard for (`tests/test_harness_parity.py`).

- Allowed tools: not decided. Codex and Genie Code meet none of G1 to G6; whether they may be used is for the
  maintainers to say.
- Kiro: not decided.
