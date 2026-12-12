# soc-software-factory

A toolbox for security teams that build assets with a coding agent at different levels of delegation:
CI guardrails, per-tool configuration, skills, sub-agents and templates, plus (later) a governed
software-factory lane. Nothing is imposed except the security baseline (the *socle*); every other asset
earns its status through use by more than one team.

**Status: early (v0.1.0-dev).** Only the CI guardrails, the installer and a Python profile exist. Skills,
sub-agents, per-tool settings and the test bench are planned and their folders are placeholders.

## Concepts

- **Change class**: C1 minor, C2 standard (plan approved before code), C3 sensitive (two reviewers, one
  in security; tests validated before code). Security-team code is C3 by default.
- **Delegation level**: D0 completion, D1 assistant, D2 supervised agent, D3 background agent (C1-C2 only),
  D4 scheduled loop (C1 only). The agent never approves or merges.
- **Commit trailers** on every commit: `Factory-Assisted: <tool>/<D0..D4>`, or `Factory-Assisted: none`. Agent-assisted
  commits also carry `Change-Class: C1|C2|C3`. `Ticket: ABC-123` is optional. All of them go in the last paragraph.

## Use it in a repository (new or existing)

### Quick start: ask your coding agent

Requirements: Python 3.9+, `git` with a configured identity, and for GitHub steps the CLI `gh` logged in
(`gh auth login`) with admin rights on the repository.

Clone this repository, write the setup skill for the agent you use, and run it in that agent:

```bash
git clone https://github.com/Shevehs/soc-software-factory.git
cd soc-software-factory
# the installed /factory skill finds the tool through this variable
export FACTORY_HOME="$PWD"
# codex, claude-code or copilot
python3 scripts/factory.py setup --harness codex
```

| Agent | Command to run in the clone |
| --- | --- |
| Claude Code | `/factory-setup` |
| Codex CLI | `$factory-setup` |
| GitHub Copilot (CLI, VS Code) | `/factory-setup` |

It asks a few questions (target repository, agent, language profile, code owner), previews the files, installs
them on a branch, waits for you to merge the pull request, then checks and applies the GitHub ruleset. It never
merges or approves, and asks before every step that publishes or changes repository rules. The installed repository
gets a `/factory` skill to check or update the setup later.

`setup` writes the skill into your agent's own skill folder (`.claude/skills`, `.agents/skills` for Codex,
`.github/skills`), which git ignores; the source is `assets/skills/`. So far `factory-setup` has been run in Claude Code only. The same steps by hand are below.

### The same by command line

The target must be a git repository (`git init` for a new one). Preview, then install and commit on a branch:

```bash
python3 scripts/factory.py init --target ../my-repo --harness codex --vendor --codeowner @you --commit --dry-run
```

```bash
python3 scripts/factory.py init --target ../my-repo --harness codex --vendor --codeowner @you --commit
```

`--commit` stops at a local commit. Push the branch and open the pull request yourself
(`git push -u origin chore/install-factory`, then `gh pr create`), or use `--push` instead of `--commit` on the first
run. In a repository that was empty, push `main` first.

`init` installs, optionally commits on a branch (`--commit`) or pushes it and opens the pull request (`--push`),
and prints what comes next. It refuses before writing anything if the index holds staged files, the branch name is
invalid or taken, or `--push` has no `origin`. Commits carry `Factory-Assisted: none`; an agent passes
`--assisted codex/D2` (or its own tool and level). In an empty repository it first creates `main`, because otherwise the first branch you
push becomes the default branch and no pull request can be opened. It makes no network access unless you pass `--push`.

After the pull request is merged, create the ruleset that blocks merging, then check what is missing:

```bash
python3 scripts/factory.py github-setup --repo OWNER/REPO --apply
```

```bash
python3 scripts/factory.py doctor --target ../my-repo --repo OWNER/REPO
```

With `--level starter`, skip `github-setup` and run `doctor` without `--repo`.

| Option of `install` / `init` | Effect |
| --- | --- |
| `--harness claude-code\|codex\|copilot` | Coding agent to write for: adapter file (`CLAUDE.md`, none for Codex, `.github/copilot-instructions.md`) and the `/factory` skill. |
| `--vendor` | Copy the CI actions and their scripts into `.github/` of the target. No commit pin, and the target does not need access to this repository. Because the checks then live in the repository they check, a pull request could edit them: keep CODEOWNERS on `/.github/` (standard level; `doctor` checks it). Without it the workflow calls this repository at a pinned commit (`--sha` and `--factory-repo` default to this checkout; the repository must be reachable from the target's Actions). |
| `--level starter` | Only secrets, Unicode and trailer checks, read-only permissions: a first try, no CODEOWNERS or ruleset needed. Default `standard`. |
| `--with-codeowners <org>` | `.github/CODEOWNERS` with teams `code-owners`, `test-owners`, `security-owners` under that org (they must exist). |
| `--codeowner @user` (or `@org/team`) | `.github/CODEOWNERS` with that single owner on every rule. Fine for a test repository, not for real use. |
| `--profile python` | Uniform `ruff.toml` and `Makefile` (`make check`), a lint step in the CI, both files protected like tests. |
| `--scaffold <package>` | With a profile, for a **new** repository: `pyproject.toml`, `src/<package>/`, `tests/`, `.gitignore`. |
| `--python-target py311` | Python target of the profile (default `py311`). |
| `--no-ci` | Skip the workflow. |

Everything is written as files you review in the pull request. Existing files are never overwritten: the new
version is written next to them as `<file>.factory-new` and the command exits with code 2. `.factory/lock.json`
records the installed version and a hash of every file: `verify` lists missing or modified files, and `update`
rewrites only the files you did not modify.

`update` keeps the options chosen at install. To change them (add a code owner, move from starter to standard),
delete `.factory/lock.json`, run `install` again with the new options, and merge any `.factory-new` file.

Without a CODEOWNERS option, write `.github/CODEOWNERS` yourself: rule 4 needs a **specific** owner (not only
`*`) for `tests/` and, with the Python profile, for `/ruff.toml` and `/Makefile`. `doctor` tells you if it is missing.

Every commit needs the trailers (`Factory-Assisted: none` is valid); `init --commit` adds them.

### What the ruleset is, and what stays manual

The ruleset (`platform/github/rulesets/default-branch.json`) is what actually **blocks** merging: one approval,
review by a code owner, approval by someone other than the last pusher, `guardrails` required, no bypass actor.
Without it the CI only reports. Use `github-setup`, **not** *Import a ruleset* in the web interface: on a test
repository the import silently left "Require review from Code Owners" off, which disables rule 4. Without `--apply`
it only compares and lists what differs; with `--apply` it creates or fixes the ruleset and reads it back, failing if
GitHub did not keep a setting. Rulesets on private repositories need a paid GitHub plan.

Stays manual:
- Decide who the code owners are, and create the teams for `--with-codeowners`.
- `deps` (dependency review) and `sast` (CodeQL) need GitHub Advanced Security on private repositories. They are
  **commented out** in the installed workflow; uncomment them where available, or use the organisation's tools.
- Complete `AGENTS.md`.
- With a ruleset and a single code owner, that owner's own pull requests cannot be merged: nobody else can give the
  code-owner review. Name a team or a second code owner, or have a second account author the pull requests.
- The ruleset asks for one approval. The second, security reviewer of a C3 change is not enforced.

## What the socle enforces today

| Socle rule | Mechanism | State |
| --- | --- | --- |
| Agent never approves or merges | Ruleset applied by `github-setup` | checked on a test repository: merge blocked without a second approver. A bot that is itself a code owner could still approve: keep agent identities out of CODEOWNERS |
| Secrets and invisible Unicode on every PR | `secrets`, `unicode` actions | run on GitHub, failing cases checked |
| Dependencies and SAST on every PR | `deps`, `sast` actions | need GHAS on private repositories, commented out by default |
| Existing tests change only with their owners | CODEOWNERS plus the ruleset's code-owner review; `protected-tests` checks a specific owner exists at the base revision | run on GitHub, failing case checked |
| No D3/D4 on C3; trailers on commits | `trailers` action (`require: "true"` in the installed workflow) | run on GitHub, rule 6 case checked |
| Sandbox, command approval, restricted network, secret reads denied | `harnesses/claude-code/`, `codex/`, `copilot/` | **planned** |
| No production data in agent context | policy, covered by the settings above | **planned** |
| Approved registry for skills, sub-agents, MCP servers | `assets/STATUS.md` | **planned** |

Details and known limits of each check: [platform/github/README.md](platform/github/README.md).
The Python profile: [assets/profiles/python/README.md](assets/profiles/python/README.md).

## Development

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_unicode.py
```

Layout and conventions for agents: [AGENTS.md](AGENTS.md). Reference and research notes: [docs/README.md](docs/README.md);
decisions: [docs/adr/](docs/adr/). Some documents are kept in local working copies only and are not part of the repository.
