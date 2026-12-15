# harnesses/claude-code

`soc-factory init --harness claude-code` installs a settings file and a command guard (below), with `CLAUDE.md`, the
[skills](../../assets/skills/README.md) in `.claude/skills/` and the `review-change` sub-agent in `.claude/agents/`. With `--codeowner` or `--with-codeowners`, the security owners own them (`/.claude/`).
A repository that already has a `settings.json` keeps it: merge the `permissions`, `sandbox` and `hooks` entries from
`settings.json.factory-new`. Without them there is no denied secret file, no sandbox and no guard; `doctor` fails until
the sandbox is on, each of the factory's deny rules is there as written (a broader rule of yours does not count)
and the guard runs.

| File | What it does |
| --- | --- |
| `.claude/settings.json` | sandbox on; secret files denied; "bypass permissions" mode disabled; editing `.github/`, `.factory/` or `.claude/` asks first |
| `.claude/hooks/guard.py` | refuses force pushes, pushes to `main` or `master`, `gh pr merge` and `gh pr review --approve`; changing itself or the settings files (yours in `~/.claude` too), and GitHub MCP merges, approvals and writes to `main` |

Sources: [settings.json](settings.json), [guard.py](../../guardrails/agents/guard.py). The Python profile adds `pypi.org` and
`files.pythonhosted.org` to the allowed domains.

Tried on macOS with Claude Code 2.1.330: reading `.env` was refused to the file tool, `cat` and a Python script, an
unlisted host and a write outside the folder were blocked, the guard refused a force push and `gh pr merge`, and edits
under `.github/`, `.factory/` and `.claude/` asked first. Not tried: Linux, WSL2, `git push` over SSH, `docker`.

## What an agent can no longer do

It cannot change the guard or a `settings.json` or `settings.local.json`, in the repository or in `~/.claude`: you do,
including a permission rule, a status line or a theme there, and merging `settings.json.factory-new`. Copying or moving
a file directly into a `.claude`, `.github` or `.github/hooks` folder, or removing one, is refused too, whichever
project it is in. An installation
whose settings you changed keeps them: until you copy the factory's two `PreToolUse` matchers, `doctor` warns that the
guard does not run before the editing and MCP tools. The [agent contract](../../docs/agent-contract.md) compares the
tools.

## What this does not guarantee

- **A developer can loosen the repository file** with their own local settings. Only managed settings are enforced.
- **The sandbox covers shell commands only** (`Bash`, `PowerShell`, `Monitor`). File reads by Claude's own tools rely
  on the deny rules. Where the [sandbox](https://code.claude.com/docs/en/sandboxing) cannot start, commands run without
  it; a blocked command can be retried outside it with an approval, which auto mode may give by itself.
- **`gh`, `docker` and `git push`, `fetch`, `pull` run outside the sandbox**, with no file or network limit; repository
  git hooks started by those commands do too. `docker` gives wide access to the machine. According to the settings
  reference, a line that chains one of them with another command stays in the sandbox.
- **The guard reads the text of a command, the path of an edit and the arguments of a GitHub MCP call.** A script, an
  interpreter, a variable or glob in place of a path, `eval` or a command it does not list can get around it; `gh api`
  and other MCP servers are not looked at; PowerShell is read as a POSIX shell. It judges a push on the branch the line switches to, even if that switch fails. It lets
  the command through if it fails, or if `python3` is missing. The GitHub ruleset is what blocks a merge.
- Test files are protected by CODEOWNERS and CI, not by a hook.

## For an organisation

[managed-settings.json](managed-settings.json) holds the same sandbox and permission settings, for an administrator
to deploy (macOS: `/Library/Application Support/ClaudeCode/`, Linux and WSL: `/etc/claude-code/`, Windows:
`C:\Program Files\ClaudeCode\`). Developers then cannot switch the sandbox off or remove a deny rule. They can still
add to the lists: commands excluded from the sandbox, allowed domains, writable paths
([how to lock those](https://code.claude.com/docs/en/sandbox-admin-config)). It does not install the guard. For a stricter
policy, see `sandbox.failIfUnavailable` (refuse to start without a sandbox) and `sandbox.allowUnsandboxedCommands`
(set to `false`: no retry outside it) in the [settings reference](https://code.claude.com/docs/en/settings-reference).
