# harnesses/copilot

`soc-factory init --harness copilot` installs, besides `AGENTS.md` and the skills:

| File | What it does |
| --- | --- |
| `.github/copilot-instructions.md` | points to `AGENTS.md` |
| `.github/agents/review-change.agent.md` | the read-only reviewer, the same file Claude Code gets |
| `.github/hooks/factory-guard.json` | runs the guard before every tool call |
| `.github/hooks/guard.py` | refuses force pushes, pushes to `main` or `master`, `gh pr merge` and `gh pr review --approve`; reading secret files with `view`, `grep` and `rg`; changing, with `edit`, `create`, `apply_patch` or `str_replace_editor`, itself, its hook file or a settings file that can switch hooks off |

Sources: [hooks.json](hooks.json) and [guard.py](../../guardrails/agents/guard.py), shared with Claude Code. The
[CODEOWNERS](../../guardrails/github/codeowners/CODEOWNERS.template) line for `/.github/` covers all of them.

**Not tried with GitHub Copilot.** Written from the documented
[hook](https://docs.github.com/en/copilot/reference/hooks-reference) and
[custom agent](https://docs.github.com/en/copilot/reference/custom-agents-configuration) formats; the tests feed the
guard the documented input. The names of the tool arguments, and the form of an `apply_patch` call, are not documented:
the guard assumes the `*** Begin Patch` format.

`doctor` and `sync` fail when `.github/copilot/settings.json`, `.github/copilot/settings.local.json`,
`.claude/settings.json` or `.claude/settings.local.json` sets `disableAllHooks`, or cannot be read.

## What this does not guarantee

- **The hooks can be switched off.** `disableAllHooks` in one of those files, or in your `~/.copilot/settings.json` (or under
  `COPILOT_HOME`), skips the guard in Copilot CLI ([reference](https://docs.github.com/en/copilot/reference/hooks-reference)). The guard
  refuses the file tools, but not a shell command, `copilot config --repo` included. A `.local` file is usually not
  committed, so only `doctor` on that workstation sees it; `doctor` does not read your user settings.
- **The hooks do not run everywhere.** Repository hooks need a trusted folder. An organisation that sets
  `allowManagedHooksOnly`, or `strictPluginOnlyCustomization` for hooks, blocks them in Copilot CLI: the guard then has
  to be shipped by the administrator.
- **A shell command can still read a secret file or rewrite the guard.** The guard sees the text of a command, not the
  files it opens. Copilot CLI and VS Code have a local
  [sandbox](https://docs.github.com/en/copilot/concepts/about-cloud-and-local-sandboxes) for the shell, off by
  default; the factory does not configure it. Keep production secrets off the machine. A search of a folder that holds
  one is not refused either.
- **Managed restrictions do not reach every cloud session.** An agent started by assigning an issue or mentioning it
  runs on GitHub Actions, where managed `permissions` and `sandbox` settings do not apply
  ([reference](https://docs.github.com/en/copilot/reference/enterprise-managed-settings-reference)).
- **Only the `bash`, `powershell`, `view`, `grep`, `rg`, `edit`, `create`, `apply_patch` and `str_replace_editor` tools
  are looked at.** An MCP tool that merges a pull request, or another way to write to a shell, goes through. Files
  under `.github/` other than the guard's, workflows included, are not protected: `CODEOWNERS` and `doctor` are what
  notice a change.
- **The guard can be worked around** (a script, an alias, a variable), and it lets the call through when it fails. A
  hook that times out lets the call through too. The GitHub ruleset is what blocks a merge.
- **Without `python3` every tool call is refused**: Copilot treats a failing hook as a refusal.
- **The hook has a `bash` command only**, so it does not run with PowerShell.
- **VS Code runs these hooks only for its Copilot session target, in preview**
  ([documentation](https://code.visualstudio.com/docs/copilot/customization/hooks)); its other targets have their own
  hooks or none of these.

## Set by hand

**Cloud agent firewall** (GitHub settings, not a file): in the repository or the organisation, under Settings >
Copilot, "Internet access". Keep it on, turn the recommended allowlist off and list the internal registries if only
those are allowed. It applies to the agent's shell, not to setup steps or MCP servers
([documentation](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/customize-the-agent-firewall)).
