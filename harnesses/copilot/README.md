# harnesses/copilot

`soc-factory init --harness copilot` installs, besides `AGENTS.md` and the skills:

| File | What it does |
| --- | --- |
| `.github/copilot-instructions.md` | points to `AGENTS.md` |
| `.github/agents/review-change.agent.md` | the read-only reviewer, the same file Claude Code gets |
| `.github/hooks/factory-guard.json` | runs the guard before every tool call |
| `.github/hooks/guard.py` | refuses force pushes, pushes to `main` or `master`, `gh pr merge` and `gh pr review --approve`, reading secret files with the `view` and `grep` tools, and changing itself or its hook file with the `edit` and `create` tools |

Sources: [hooks.json](hooks.json) and [guard.py](../../guardrails/agents/guard.py), shared with Claude Code. The
[CODEOWNERS](../../guardrails/github/codeowners/CODEOWNERS.template) line for `/.github/` covers all of them.

**Not tried with GitHub Copilot.** Written from the documented
[hook](https://docs.github.com/en/copilot/reference/hooks-configuration) and
[custom agent](https://docs.github.com/en/copilot/reference/custom-agents-configuration) formats; the tests feed the
guard the documented input. The names of the tool arguments are not documented.

## What this does not guarantee

- **A shell command can still read a secret file.** The guard sees the text of a command, not the files it opens, and
  nothing here sandboxes the shell. Keep production secrets off the machine. A search of a folder that holds one is not
  refused either.
- **The agent can still rewrite its guard**, with a shell command or with an edit tool not named here
  (`apply_patch`, for one). Other files under
  `.github/`, workflows included, are not protected. `CODEOWNERS` and `doctor` are what notice a change.
- **Only the `bash`, `powershell`, `view`, `grep`, `edit` and `create` tools are looked at.** Other tools are not: an MCP tool that
  merges a pull request, or another way to read or write to a shell, goes through.
- **The guard can be worked around** (a script, an alias, a variable), and it lets the call through when it fails. A
  hook that times out lets the call through too. The GitHub ruleset is what blocks a merge.
- **Without `python3` every tool call is refused**: Copilot treats a failing hook as a refusal.
- **The hook has a `bash` command only**, so it does not run with PowerShell.
- **Whether VS Code runs hooks is not documented.** They are documented for Copilot CLI and the cloud agent.

## Set by hand

**Cloud agent firewall** (GitHub settings, not a file): in the repository or the organisation, under Settings >
Copilot, "Internet access". Keep it on, turn the recommended allowlist off and list the internal registries if only
those are allowed. It applies to the agent's shell, not to setup steps or MCP servers
([documentation](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/customize-the-agent-firewall)).
