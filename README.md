# soc-software-factory

A toolbox for security teams that build assets with a coding agent at different levels of delegation:
CI guardrails, per-tool configuration, skills, sub-agents and templates, plus (later) a governed
software-factory lane. Nothing is imposed except the security baseline (the *socle*); assets brought in from
outside earn their status through use by more than one team.

The factory is made for security teams, not for software development in general: it will carry a **SOC semantic layer**,
the shared definitions an agent needs to do this work (data sources, fields, vocabulary, detection conventions),
reviewed like code and installed with the guardrails. **Planned: not designed or built yet.**

**Status: early (v0.1.0-dev).** The CI guardrails, the `soc-factory` installer, a Python profile, six skills, one review sub-agent and its trial cases exist.
Further skills and sub-agents, settings for Codex and the guardrail test bench are planned.

## Contents

- [Concepts](#concepts)
- [Lifecycle](#lifecycle)
- [Target architecture](#target-architecture)
- [Install the command](#install-the-command)
- [Use it in a repository (new or existing)](#use-it-in-a-repository-new-or-existing)
  - [Step 1: install the files](#step-1-install-the-files)
  - [Step 2: setting merging rulesets](#step-2-setting-merging-rulesets)
  - [Check what is missing](#check-what-is-missing)
  - [Keep it up to date](#keep-it-up-to-date)
- [The socle: eight security rules](#the-socle-eight-security-rules)
- [Documentation](#documentation)
- [Development](#development)
- [License](#license)

## Concepts

- **Change class**: C1 minor, C2 standard (plan approved before code), C3 sensitive (two reviewers, one
  in security; tests validated before code). Security-team code is C3 by default.
- **Delegation level**: D0 completion, D1 assistant, D2 supervised agent, D3 background agent (C1-C2 only),
  D4 scheduled loop (C1 only). The agent never approves or merges.
- **Commit trailers** on every commit: `Factory-Assisted: <tool>/<D0..D4>`, or `Factory-Assisted: none`. Agent-assisted
  commits also carry `Change-Class: C1|C2|C3`, and so does every commit of a pull request that touches a path of a
  minimum class (`.factory/policy.json` and the factory's own: the files that steer agents and checks are C3). `Ticket: ABC-123` is optional. All of them go in the last paragraph.
  In commit lines, write the code only: `C3`, not `C3 (sensitive)`.

## Lifecycle

The factory's assets target a generic eight-step process. How many steps a change takes depends on its class: a C1
change skips specification and planning.

**Frame → Specify → Plan → Implement → Verify → Review → Deliver → Operate and learn**

Today the factory is strongest at verification and review; specification and planning are asked of the agent, not
enforced, and it has nothing yet for delivery and operations. Step by step, with what enforces it: [docs/lifecycle.md](docs/lifecycle.md).

## Target architecture

![Target architecture of the factory: a control plane (policy, soc-factory, workflow coordinator) above an execution plane (agent execution, engineering and verification), with knowledge and assets, and evaluation and evidence. Delivery is marked not decided.](docs/target-architecture.svg)

Where the factory is going, not what is built today: most of it is not built, and delivery is not decided. The control
plane decides and applies; the execution plane cannot change it. A person reviews and merges, never the agent. What
exists today, part by part: [ADR 0011](docs/adr/0011-target-architecture.md).

## Install the command

Once per workstation, from any folder. Requirements: [`uv`](https://docs.astral.sh/uv/) and `git`. It installs
`soc-factory` in your user profile and changes no repository. If the shell does not find `soc-factory` afterwards, run
`uv tool update-shell` and open a new terminal.

```bash
uv tool install git+https://github.com/Shevehs/soc-software-factory
```

This installs the current head of `main`, and the command records which commit that was. To choose the commit, for
example so that a team runs the same one, add `@<full commit SHA>`. From a private copy of this repository, `git` must be able to
read it (`gh auth setup-git` if you use `gh`).

`soc-factory upgrade` moves to the current head of `main`; `--dry-run` only shows the two commits, and
`--to <commit>` chooses one. `soc-factory --version` prints the version and the commit.

## Use it in a repository (new or existing)

The **target repository** is the one you want to protect. Setting it up takes two steps, in this order:

| Step | Command | What it changes |
| --- | --- | --- |
| 1. Install the files | `soc-factory init` | files in the repository, merged through a pull request |
| 2. Setting merging rulesets | `soc-factory github-setup` | a setting on GitHub (the ruleset); no file, nothing to commit |

Do step 2 after the pull request of step 1 is merged: the ruleset applies to every change to the default branch.

`init` writes the guardrails, `AGENTS.md`, the `/soc-factory`, `/specify-change`, `/plan-change`, `/check-dependency`, `/fix-finding` and `/crypto-inventory` skills (none for Genie Code) and, for Claude Code and Copilot, the `review-change` sub-agent into the target repository,
and only there. Nothing is written to your agent configuration (`~/.claude`, `~/.codex`, ...).

Requirements: the command above, `git` with a configured identity, and for GitHub steps the CLI `gh` logged in
(`gh auth login`) with admin rights on the repository.

### Step 1: install the files

Run the commands inside the target repository (`git init` for a new one), or name it with `--target <path>`
(required to install into a copy of the factory, or into a home folder kept under git).
The files must reach the default branch through a pull request: run `init` from that branch, as the pull request targets
the branch checked out. `init` only writes the files, unless you add a flag:

| Flag | `init` also | Left to you |
| --- | --- | --- |
| none | nothing | branch, commit, push, open the pull request, merge it |
| `--commit` | commits on a new branch (`chore/install-factory`) | push, open the pull request, merge it |
| `--push` | commits, pushes and opens the pull request | review and merge it |

Choose the flag before the real run: it cannot be added by running `init` again. With `--commit` or `--push`, add
`--assisted` to declare in the commit who wrote it: `none` if no agent helped, or the agent and its level, D0 to D2
(`codex/D2`). The commit also carries `Change-Class: C3`: installing guardrails is sensitive.
`--push` needs a remote named `origin`. In a repository that was empty, push the default branch first (`--push` does it
for you). The command prints the next steps.

It adds these files:

| Files | What they are for |
| --- | --- |
| `.github/workflows/guardrails.yml` | the check that runs on every pull request (not with `--no-ci`) |
| `.github/factory/actions/`, `.github/scripts/` | the code of each check, copied into your repository (not with `--pinned-actions`, `--sha`, `--factory-repo` or `--no-ci`) |
| `.github/CODEOWNERS` | who must approve which files (with `--codeowner` or `--with-codeowners`) |
| `.github/pull_request_template.md` | the description and checklist of a pull request |
| `AGENTS.md` | the rules for coding agents; complete its `TODO` sections |
| the skills `soc-factory`, `specify-change`, `check-dependency`, `plan-change`, `fix-finding`, `crypto-inventory` | what your agent does on request: [what each is for](assets/skills/README.md); instructions, not locks (`.claude/`, `.agents/` or `.github/skills/`; not for [Genie Code](harnesses/genie-code/README.md)) |
| `.claude/agents/review-change.md` | for Claude Code: a read-only review of a change before its pull request; advice, not an approval |
| `CLAUDE.md` or `.github/copilot-instructions.md` | for Claude Code or Copilot: points to `AGENTS.md` |
| `.github/agents/review-change.agent.md`, `.github/hooks/` | for Copilot: the same reviewer, and a command guard run before each tool call |
| `.claude/settings.json`, `.claude/hooks/guard.py` | for Claude Code: [sandbox, denied secrets and a command guard](harnesses/claude-code/README.md) |
| `.factory/lock.json` | what was installed, used by `update` and `doctor` |
| `.factory/policy.json` | the paths of yours that raise the class of a change, on top of the factory's (not with `--no-ci`) |

A language profile (`--profile python`) adds its own configuration, such as `ruff.toml` and `Makefile`.

Preview, then install:

```bash
soc-factory init --harness codex --codeowner @you --dry-run
```

```bash
soc-factory init --harness codex --codeowner @you
```

In a terminal, `init` asks for what you leave out (coding agent, code owner, level and profile), shows the files and
waits for your yes. Then open your agent in the repository and run `/soc-factory setup` (`$soc-factory setup` in Codex) for
the pull request and the ruleset. Before anything is pushed, the agent says what would block pull requests in this
repository (tests, lint, secrets, code owners) and drafts the `TODO` sections of `AGENTS.md`.

Existing files are never overwritten. All options (other agents, code owners, starter level, language profile), updates and what stays manual:
[docs/usage.md](docs/usage.md).

### Step 2: setting merging rulesets

Once the pull request is merged, create the ruleset:

```bash
soc-factory github-setup --apply
```

Run it in the repository: the name is read from `origin` (on github.com), or given with `--repo OWNER/REPO`. If a
`factory-guardrails` ruleset already exists, your own settings in it are kept: see below.

The ruleset protects the default branch, with no exception for anyone:

| Blocked | Unless |
| --- | --- |
| pushing directly to the branch | the change goes through a pull request |
| merging with a failing or missing `guardrails` check | the check passes on an up-to-date branch |
| merging your own work alone | someone other than the last pusher approves, including a code owner for files listed in `CODEOWNERS` |
| merging after new commits | they are approved again |
| merging with open review comments | the threads are resolved |
| force-pushing or deleting the branch | never allowed |

The `guardrails` check fails on:

- a secret anywhere in the history of the branch;
- invisible or bidirectional Unicode characters;
- a commit with missing or invalid trailers (`Factory-Assisted`, plus `Change-Class` when an agent helped), or a
  delegation level not allowed for its change class;
- a commit that declares a class below the minimum of a path the pull request touches, or none at all;
- a change to existing tests or protected files that have no specific code owner;
- lint or format errors, with the Python profile;
- failing Python tests, when the repository has a `tests/` folder (`--no-tests` turns this off).

`--level starter` runs the first three only, and the tests. Dependency and code analysis are off by default: see
[guardrails/github](guardrails/github/README.md).

Without the ruleset the checks only report. GitHub does not enforce rulesets on a private repository of a free account.
A single code owner cannot merge their own pull requests.

### Check what is missing

`doctor` changes nothing: it reports what is missing or outdated, in your folder and on GitHub: the repository of
`origin` when it is on github.com, or the one given with `--repo`. `--offline` skips GitHub. Run it after step 2, and
again after an update.

```bash
soc-factory doctor
```

### Keep it up to date

`soc-factory sync`, run in the repository, says what the next step is: upgrade the command, update the files or set the
ruleset. It changes nothing; run the command it gives, then `sync` again.

### Optional: check before committing

To catch secrets and invisible Unicode before a commit, install the optional hook in your clone
(it needs `gitleaks`, and can be skipped, so CI remains the control): `soc-factory hook install`.

## The socle: eight security rules

The only rules imposed on a team that uses a coding agent.

1. No production data in a coding agent's context: analyses and aggregates only, at worst tokenised or masked data.
2. An agent never approves or merges; merges are approved by human code owners.
3. Secrets are detected before the commit; secrets, dependencies, SAST and invisible Unicode are scanned on every
   pull request.
4. Existing tests change only with their owners' agreement (CODEOWNERS).
5. The agent runs sandboxed, with command approval, restricted network access and secret reads denied (the
   delegation level from which this applies, D2 (supervised agent) or D3 (background agent), is still to be confirmed).
6. No D3 (background agent) or D4 (scheduled loop) work on C3 (sensitive) changes, without exception.
7. Skills, sub-agents and MCP servers from outside come from an approved registry, with pinned versions and a security
   review; the factory's own are reviewed in the pull request that changes them.
8. Contributions produced with an agent at D2 (supervised agent) and above carry a commit trailer (the installed workflow asks for
   one on every commit, `none` included).

**Not all eight are enforced yet.** At the standard level with the ruleset applied, rules 2, 4, 6 and 8 are enforced
on GitHub (6 and 8 on the trailers the author declares). Rule 3 only in part: dependency and SAST scans are off by
default and the check before the commit is only an optional hook; rules 5 and 7 in part; rule 1 is planned. Details: [docs/security-baseline.md](docs/security-baseline.md).

## Documentation

| To | Read |
| --- | --- |
| choose options, update, set code owners | [docs/usage.md](docs/usage.md) |
| see which steps of a change are covered | [docs/lifecycle.md](docs/lifecycle.md) |
| see how far each security rule is enforced | [docs/security-baseline.md](docs/security-baseline.md) |
| know what each check does and its limits | [guardrails/github](guardrails/github/README.md) |
| set up a coding agent | [Claude Code](harnesses/claude-code/README.md), [Codex](harnesses/codex/README.md), [Copilot](harnesses/copilot/README.md), [Genie Code](harnesses/genie-code/README.md) |
| see the skills, sub-agents and profiles | [skills](assets/skills/README.md), [sub-agents](assets/agents/README.md), [Python profile](assets/profiles/python/README.md) |
| understand a decision | [docs/adr/](docs/adr/) |
| browse research notes | [docs/README.md](docs/README.md) |

## Development

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_unicode.py
```

In a clone the installer also runs without being installed (`python3 scripts/factory.py`).

Layout and conventions for agents: [AGENTS.md](AGENTS.md). Some documents are kept in local working copies only and are not part of the repository.

## License

[Apache License 2.0](LICENSE).
