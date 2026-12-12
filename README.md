# soc-software-factory

A toolbox for security teams that build assets with a coding agent at different levels of delegation:
CI guardrails, per-tool configuration, skills, sub-agents and templates, plus (later) a governed
software-factory lane. Nothing is imposed except the security baseline (the *socle*); every other asset
earns its status through use by more than one team.

The factory is made for security teams, not for software development in general: it will carry a **SOC semantic layer**,
the shared definitions an agent needs to do this work (data sources, fields, vocabulary, detection conventions),
reviewed like code and installed with the guardrails. **Planned: not designed or built yet.**

**Status: early (v0.1.0-dev).** The CI guardrails, the `soc-factory` installer, a Python profile and two skills exist.
The skill library, sub-agents, per-agent settings and the test bench are planned and their folders are placeholders.

## Concepts

- **Change class**: C1 minor, C2 standard (plan approved before code), C3 sensitive (two reviewers, one
  in security; tests validated before code). Security-team code is C3 by default.
- **Delegation level**: D0 completion, D1 assistant, D2 supervised agent, D3 background agent (C1-C2 only),
  D4 scheduled loop (C1 only). The agent never approves or merges.
- **Commit trailers** on every commit: `Factory-Assisted: <tool>/<D0..D4>`, or `Factory-Assisted: none`. Agent-assisted
  commits also carry `Change-Class: C1|C2|C3`. `Ticket: ABC-123` is optional. All of them go in the last paragraph.

## Install the command

Once per workstation, from any folder. Requirements: [`uv`](https://docs.astral.sh/uv/) and `git`. It installs
`soc-factory` in your user profile and changes no repository. If the shell does not find `soc-factory` afterwards, run
`uv tool update-shell` and open a new terminal.

```bash
uv tool install git+https://github.com/Shevehs/soc-software-factory
```

This installs the current head of `main`, and the command records which commit that was. To choose the commit, for
example so that a team runs the same one, add `@<full commit SHA>`. While the repository is private, `git` must be able to read it
(`gh auth setup-git` if you use `gh`).

`soc-factory upgrade` moves to the current head of `main`; `--dry-run` only shows the two commits, and
`--to <commit>` chooses one. `soc-factory --version` prints the version and the commit.

## Use it in a repository (new or existing)

The **target repository** is the one you want to protect. `soc-factory init` writes the guardrails, `AGENTS.md` and the
`/factory` skill into it, and only there: they are committed and reviewed in a pull request. Nothing is written to your
agent configuration (`~/.claude`, `~/.codex`, ...).

Requirements: the command above, `git` with a configured identity, and for GitHub steps the CLI `gh` logged in
(`gh auth login`) with admin rights on the repository.

### Install the guardrails

Run the commands inside the target repository (`git init` for a new one), or name it with `--target <path>`
(required to install into a copy of the factory, or into a home folder kept under git).
Preview, then install and commit on a branch:

```bash
soc-factory init --harness codex --codeowner @you --commit --dry-run
```

```bash
soc-factory init --harness codex --codeowner @you --commit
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
soc-factory github-setup --repo OWNER/REPO --apply
```

```bash
soc-factory doctor --repo OWNER/REPO
```

With `--level starter`, skip `github-setup` and run `doctor` without `--repo`.

| Option of `install` / `init` | Effect |
| --- | --- |
| `--harness claude-code\|codex\|copilot` | Coding agent to write for: adapter file (`CLAUDE.md`, none for Codex, `.github/copilot-instructions.md`) and the `/factory` skill. |
| (default) | The CI actions and their scripts are copied into `.github/` of the target: the target does not need access to this repository. Because the checks then live in the repository they check, a pull request could edit them: keep CODEOWNERS on `/.github/` and the ruleset (standard level; `doctor` checks both). |
| `--pinned-actions` | The workflow calls this repository at a pinned commit instead (`--sha` and `--factory-repo` default to where the command comes from, for a command installed from GitHub; the repository must be reachable from the target's Actions). |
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

After `soc-factory upgrade`, `soc-factory update` brings the target up to date, in a pull
request (add `--sha <commit>` with `--pinned-actions`). It refuses a repository installed by a newer version unless
you pass `--allow-downgrade`; until the first release all builds are `0.1.0-dev` and cannot be told apart this way.

`update` keeps the options chosen at install. To change them (add a code owner, move from starter to standard),
delete `.factory/lock.json`, run `soc-factory install` again with the new options, and merge any `.factory-new` file.

Without a CODEOWNERS option, write `.github/CODEOWNERS` yourself. Each of these needs a **specific** owner (`*` does
not count): `tests/`, `/.github/` (workflow, copied actions and scripts, CODEOWNERS itself), `/.factory/` and, with
the Python profile, `/ruff.toml` and `/Makefile`. `doctor` names what is missing.

Every commit needs the trailers (`Factory-Assisted: none` is valid); `init --commit` adds them.

### What the ruleset is, and what stays manual

The ruleset (`guardrails/github/rulesets/default-branch.json`) is what actually **blocks** merging: one approval,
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

## The socle: eight security rules

The only rules imposed on a team that uses a coding agent.

1. No production data in a coding agent's context: analyses and aggregates only, at worst tokenised or masked data.
2. An agent never approves or merges; merges are approved by human code owners.
3. Secrets are detected before the commit; secrets, dependencies, SAST and invisible Unicode are scanned on every
   pull request.
4. Existing tests change only with their owners' agreement (CODEOWNERS).
5. The agent runs sandboxed, with command approval, restricted network access and secret reads denied (the
   delegation level from which this applies, D2 or D3, is still to be confirmed).
6. No D3 or D4 work on C3 changes, without exception.
7. Skills, sub-agents and MCP servers come from an approved registry, with pinned versions and a security review.
8. Contributions produced with an agent at D2 and above carry a commit trailer (the installed workflow asks for
   one on every commit, `none` included).

### What is enforced today

| Rule | Mechanism | State |
| --- | --- | --- |
| 2. Agent never approves or merges | Ruleset applied by `github-setup` | checked on a test repository: merge blocked without a second approver. A bot that is itself a code owner could still approve: keep agent identities out of CODEOWNERS |
| 3. Secrets detected before the commit | none yet | **planned** |
| 3. Secrets and invisible Unicode on every PR | `secrets`, `unicode` actions | run on GitHub, failing cases checked |
| 3. Dependencies and SAST on every PR | `deps`, `sast` actions | need GHAS on private repositories, commented out by default |
| 4. Existing tests change only with their owners | CODEOWNERS plus the ruleset's code-owner review; `protected-tests` checks a specific owner exists at the base revision | run on GitHub, failing case checked |
| 6 and 8. No D3/D4 on C3; trailers on commits | `trailers` action (`require: "true"` in the installed workflow) | run on GitHub, rule 6 case checked |
| 5. Sandbox, command approval, restricted network, secret reads denied | `harnesses/claude-code/`, `codex/`, `copilot/` | **planned** |
| 1. No production data in agent context | policy, covered by the settings above | **planned** |
| 7. Approved registry for skills, sub-agents, MCP servers | `assets/STATUS.md` | **planned** |

Details and known limits of each check: [guardrails/github/README.md](guardrails/github/README.md).
The Python profile: [assets/profiles/python/README.md](assets/profiles/python/README.md).

## Development

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_unicode.py
```

In a clone the installer also runs without being installed (`python3 scripts/factory.py`), and
`python3 scripts/factory.py setup --harness <agent>` writes the `factory-setup` skill, which walks an agent through the
installation. That skill is to be replaced by a single `/soc-factory` skill
([ADR 0002](docs/adr/0002-install-as-a-cli.md)).

Layout and conventions for agents: [AGENTS.md](AGENTS.md). Reference and research notes: [docs/README.md](docs/README.md);
decisions: [docs/adr/](docs/adr/). Some documents are kept in local working copies only and are not part of the repository.
