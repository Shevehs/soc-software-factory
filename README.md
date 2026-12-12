# soc-software-factory

A toolbox for security teams that build assets with a coding agent at different levels of delegation:
CI guardrails, per-tool configuration, skills, sub-agents and templates, plus (later) a governed
software-factory lane. Nothing is imposed except the security baseline (the *socle*); every other asset
earns its status through use by more than one team.

**Status: early (v0.1.0-dev).** Only the CI guardrails and the installer exist. Skills, sub-agents,
per-tool settings and the test bench are planned and their folders are placeholders.

## Concepts

- **Change class**: C1 minor, C2 standard (plan approved before code), C3 sensitive (two reviewers, one
  in security; tests validated before code). Security-team code is C3 by default.
- **Delegation level**: D0 completion, D1 assistant, D2 supervised agent, D3 background agent (C1-C2 only),
  D4 scheduled loop (C1 only). The agent never approves or merges.
- **Commit trailers** on every commit made with agent help:
  `Factory-Assisted: <tool>/<D0..D4>`, `Change-Class: C1|C2|C3`, optional `Ticket: ABC-123`.

## What the socle enforces today

| Socle rule | Mechanism in this repository | State |
| --- | --- | --- |
| Agent never approves or merges | Ruleset: one approval, code-owner review, no bypass actor (`platform/github/rulesets/`). A bot or token that is itself a code owner could still approve: keep agent identities out of CODEOWNERS | written, not run |
| Secrets, dependencies, SAST, invisible Unicode on every PR | `.github/actions/{secrets,deps,sast,unicode}` | secrets and Unicode run on GitHub; `deps` and `sast` need GHAS on private repositories and are commented out by default |
| Existing tests change only with their owners | CODEOWNERS plus the ruleset's code-owner review do the enforcing; the `protected-tests` action checks that a specific (non catch-all) owner exists at the base revision | written, scripts tested |
| No D3/D4 on C3; trailers on agent-assisted commits | `trailers` action | written, scripts tested |
| Sandbox, command approval, restricted network, secret reads denied | `platform/claude-code/`, `codex/`, `copilot/` | **planned** |
| No production data in agent context | policy, covered by the settings above | **planned** |
| Approved registry for skills, sub-agents, MCP servers | `assets/STATUS.md` | **planned** |

Known limits of each check are in [platform/github/README.md](platform/github/README.md).

## Using it in another repository (new or existing)

The installer is a single Python file. It currently needs no third-party package, makes no network access
and sends no telemetry (convenience, not a rule: see [ADR 0001](docs/adr/0001-dependencies-and-package-index.md)).
It copies files into the target, so you review the result as a normal diff.

```bash
git clone <this repository> && cd soc-software-factory
SHA=$(git rev-parse HEAD)    # pin: full commit SHA (40 hex, or 64 for a SHA-256 repository), never a branch or tag

python3 scripts/factory.py install --tool claude-code --target ../my-repo \
    --factory-repo my-org/soc-software-factory --sha "$SHA" --dry-run     # preview
python3 scripts/factory.py install --tool claude-code --target ../my-repo \
    --factory-repo my-org/soc-software-factory --sha "$SHA"

python3 scripts/factory.py verify --target ../my-repo     # missing or locally modified files
python3 scripts/factory.py update --target ../my-repo --sha <new SHA>
```

`--tool` is `claude-code`, `codex` or `copilot`. It installs `AGENTS.md` (an index to complete),
the tool adapter (`CLAUDE.md` importing `AGENTS.md`, or `.github/copilot-instructions.md`), a pull
request template and `.github/workflows/guardrails.yml` pinned to your SHA. Add `--with-codeowners <org>` for a CODEOWNERS
file (the teams `code-owners`, `test-owners`, `security-owners` must exist in that org), `--codeowner @user`
(or `@org/team`) for a CODEOWNERS file with that single owner on every rule (test repositories), or `--no-ci`
to skip the workflow. With `--profile`, the profile's protected files get their own CODEOWNERS line.

- **Language profile** (`--profile python`): uniform `ruff.toml` and `Makefile` (`make check`), a CI lint step,
  and `ruff.toml`/`Makefile` protected like tests. For a new repository add `--scaffold <package>` to create
  `pyproject.toml`, `src/<package>/`, `tests/` and `.gitignore`. See `assets/profiles/python/README.md`.
- **Existing repository**: files that already exist are never overwritten. The new version is written next
  to them as `<file>.factory-new` and the command exits with code 2, so you merge by hand.
- **Updates**: `.factory/lock.json` records the installed version and a hash of every file. `update` only
  rewrites files you have not modified; the others get a `.factory-new` copy.

Then, in the target repository, complete the `TODO` sections of `AGENTS.md`, and apply the ruleset in
[platform/github/rulesets/default-branch.json](platform/github/rulesets/default-branch.json).
The factory repository must be reachable from the target repository's Actions (public, or internal/private
with "Accessible from repositories in the organization" enabled).

## Development

```bash
python3 -m unittest discover -s tests -v
```

Layout and conventions for agents: [AGENTS.md](AGENTS.md). Reference and research notes: [docs/README.md](docs/README.md).
Some documents are kept in local working copies only and are not part of the repository.
