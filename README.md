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
- **Commit trailers** on every commit made with agent help:
  `Factory-Assisted: <tool>/<D0..D4>` (or `none`), `Change-Class: C1|C2|C3`, optional `Ticket: ABC-123`.

## Use it in a repository (new or existing)

Four steps. Steps 1 and 2 are scripts, step 3 is a normal pull request, step 4 is GitHub configuration
(partly scripted, see what stays manual at the end).

**Before you start**
- Python 3.9+, `git`, and the GitHub CLI `gh` logged in (`gh auth login`) for step 4.
- The factory repository must be reachable from the target repository's Actions: public, or private/internal
  with *Settings > Actions > General > Access* set to "Accessible from repositories in the organization"
  (or "owned by the user" on a personal account). Without it the target's CI fails at once.

### 1. Install the files

```bash
git clone <this repository> && cd soc-software-factory
SHA=$(git rev-parse HEAD)   # pin: full commit SHA (40 hex, or 64 in a SHA-256 repository), never a branch or tag

python3 scripts/factory.py install --tool codex --target ../my-repo \
    --factory-repo my-org/soc-software-factory --sha "$SHA" --dry-run      # preview, writes nothing
python3 scripts/factory.py install --tool codex --target ../my-repo \
    --factory-repo my-org/soc-software-factory --sha "$SHA"
```

It writes `AGENTS.md` (an index you complete), a pull request template, the tool adapter and
`.github/workflows/guardrails.yml` pinned to your SHA. It makes no network access and sends no telemetry.

| Option | Effect |
| --- | --- |
| `--tool claude-code\|codex\|copilot` | Which adapter file to write (`CLAUDE.md`, none for Codex, `.github/copilot-instructions.md`). |
| `--with-codeowners <org>` | `.github/CODEOWNERS` with teams `code-owners`, `test-owners`, `security-owners` under that org (they must exist). |
| `--codeowner @user` (or `@org/team`) | `.github/CODEOWNERS` with that single owner on every rule. Fine for a test repository, not for real use. |
| `--profile python` | Uniform `ruff.toml` and `Makefile` (`make check`), a lint step in the CI, both files protected like tests. |
| `--scaffold <package>` | With a profile, for a **new** repository: `pyproject.toml`, `src/<package>/`, `tests/`, `.gitignore`. |
| `--python-target py311` | Python target of the profile (default `py311`). |
| `--no-ci` | Skip the workflow. |

Without a CODEOWNERS option, write `.github/CODEOWNERS` yourself: rule 4 needs a **specific** owner
(not only `*`) for `tests/` and, with the Python profile, for `/ruff.toml` and `/Makefile`.

Existing files are never overwritten: the new version is written next to them as `<file>.factory-new` and the
command exits with code 2, so you merge by hand.

### 2. Check and keep it up to date

```bash
python3 scripts/factory.py verify --target ../my-repo                  # missing or locally modified files
python3 scripts/factory.py update --target ../my-repo --sha <new SHA>  # only rewrites files you did not modify
```

`.factory/lock.json` records the installed version and a hash of every file.

### 3. Open a pull request with the result

Commit on a branch, push, open a PR. **Every commit needs the trailers** (`Factory-Assisted: none` is valid):

```bash
git commit -m "chore: install factory guardrails" -m "Factory-Assisted: none"
```

The `guardrails` check must be green before step 4. Then complete the `TODO` sections of `AGENTS.md`.

A brand-new empty repository has no default branch yet: push an initial commit to `main` first, otherwise the
first branch you push becomes the default and no pull request can be opened.

### 4. Apply the GitHub settings

The ruleset (`platform/github/rulesets/default-branch.json`) is what actually **blocks** merging: one approval,
review by a code owner, approval by someone other than the last pusher, `guardrails` required, no bypass actor.
Without it the CI only reports.

Let the script do it, **not** *Import a ruleset* in the web interface: on a test repository the import silently
left "Require review from Code Owners" off, which disables rule 4.

```bash
python3 scripts/factory.py github-setup --repo OWNER/REPO            # check only: lists what differs, changes nothing
python3 scripts/factory.py github-setup --repo OWNER/REPO --apply    # create or fix the ruleset, then read it back
```

It needs `gh` logged in with admin rights on the repository. `--apply` reads the ruleset back and fails if GitHub
did not keep a setting (`require_code_owner_review`, no bypass actor, required check). Run the check again
whenever you want to know whether someone changed the rules. Plans differ: rulesets on private repositories need a
paid GitHub plan.

### What stays manual

- Decide who the code owners are, and create the teams for `--with-codeowners`.
- `deps` (dependency review) and `sast` (CodeQL) need GitHub Advanced Security on private repositories. They are
  **commented out** in the installed workflow; uncomment them where available, or use the organisation's tools.
- Complete `AGENTS.md`.
- With a ruleset and a single code owner, nobody can merge their own pull request: a second account is needed.

## What the socle enforces today

| Socle rule | Mechanism | State |
| --- | --- | --- |
| Agent never approves or merges | Ruleset applied by `github-setup` | checked on a test repository: merge blocked without a second approver. A bot that is itself a code owner could still approve: keep agent identities out of CODEOWNERS |
| Secrets and invisible Unicode on every PR | `secrets`, `unicode` actions | run on GitHub, failing cases checked |
| Dependencies and SAST on every PR | `deps`, `sast` actions | need GHAS on private repositories, commented out by default |
| Existing tests change only with their owners | CODEOWNERS plus the ruleset's code-owner review; `protected-tests` checks a specific owner exists at the base revision | run on GitHub, failing case checked |
| No D3/D4 on C3; trailers on commits | `trailers` action (`require: "true"` in the installed workflow) | run on GitHub, rule 6 case checked |
| Sandbox, command approval, restricted network, secret reads denied | `platform/claude-code/`, `codex/`, `copilot/` | **planned** |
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
