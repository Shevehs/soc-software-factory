# 0004. A local command that runs the checks before the push

Status: proposed. Built so far: `check --staged` and the hook; the rest is not.

## Context

The security baseline's checks run only in CI, on a pull request (the Python profile's `make check` covers lint and
format locally, not these). A developer or an agent learns of a failure after pushing, and a
secret has by then reached the server. Socle rule 3 asks for secrets to be detected before the commit, and nothing does
it today ([security baseline](../security-baseline.md)).

Uber's account of its own factory puts each check in the fastest loop that can answer it, with a local validation
before the push ([slides, PortCon 2026](https://eng.uber.com/slides/portcon/deck.html), slides 15 and 16; the slides
were read, not the talk; checked 2026-12-14: the page no longer returns the slide text and no other copy was found, so
this rests on the reading of 2026-12-12).

## Decision

Add `soc-factory check` to the command ([ADR 0002](0002-install-as-a-cli.md)). It runs on a workstation, in a target
repository, with or without a coding agent. **It is a convenience: CI and the ruleset remain what blocks.** Anyone can
skip it, and nothing relies on its result.

### Two uses

| Command | What it reads | Use |
|---|---|---|
| `soc-factory check --staged` | the staged files, copied out of the index, not the working copy | before a commit: secrets and invisible Unicode (rule 3) |
| `soc-factory check` | what is committed: all files at `HEAD`, and the commits since the merge base with the default branch | before a push |

Like CI, it reads commits: uncommitted changes are not checked, and it says so when there are some. The secret scan
covers the history, so a secret committed and then removed is still found.

### What it runs

| Check | Locally | Needs |
|---|---|---|
| Invisible and bidirectional Unicode | yes | nothing more |
| Secrets | yes | a `gitleaks` program already installed |
| Commit trailers | yes, on the commits already made | nothing more |
| Protected tests | yes, with CODEOWNERS read at the default branch as last fetched, as CI reads it at the base | nothing more |
| Python lint and format | yes, with the Python profile, on the files CI would lint | `ruff`, at the version the factory pins |
| Dependency scan, SAST | **no** | GitHub services when this was decided; OSV-Scanner and Bandit since ADR 0014, not yet run by `check` |

The level and the profile come from `.factory/lock.json`, the options of each check (trailers required, lint scope,
extra protected files) from the installed workflow. The repository can edit both, so they are not trusted to hide
anything: every check of the table is listed in the result, including those left out and why. When the workflow does
not enable a check, the result says "not enabled", not that CI will run it. Without a workflow (`--no-ci`), the lock
file alone selects the checks. `check --staged` is the exception: it always runs the secret scan and the Unicode check,
whatever the lock and the workflow say, so that a branch cannot switch them off.

### Rules

- **It never reports success for what did not run.** Every check ends as passed, failed, not run or not enabled, with
  the reason. Exit code 0: every enabled check that can run locally ran and passed, and at least one did. 1: a check
  failed. 2: none failed, but one that can run locally did not (missing program, wrong `ruff` version, default branch
  unknown), or nothing ran. The dependency scan and SAST never change the exit code.
- **The repository being checked does not choose the code that runs.** The command uses the scripts shipped with it, not
  the copies in the repository (when they differ, it says so and points to `doctor`). It refuses a `gitleaks` or `ruff`
  found inside the repository, and runs `git` without the programs the repository's configuration can name.
- **`check` changes no file**, makes no commit and installs no hook. `ruff` runs without fixes or cache, whatever the
  repository's configuration says.
- **No network access**: it downloads no tool and no image, and does not fetch. This is stricter than
  [ADR 0001](0001-dependencies-and-package-index.md), which allows access the user configured.
- It does not run the project's tests.

### An optional pre-commit hook

`soc-factory hook install` adds a git pre-commit hook to the clone, so that `check --staged` runs without anyone
thinking of it on `git commit`. **It is an aid, not the enforcement of rule 3:** `git commit --no-verify` skips it, an agent can do the
same, a commit made in the GitHub web editor never meets it, and git creates commits without it in other cases
(`cherry-pick`, `revert`, `rebase`, a `merge` without conflict). A bypassable hook is still worth having, since most
secrets are committed by mistake.

- Installed only when asked, never by `init`. It is a file of the clone, not of the repository: no tracked hook and no
  `core.hooksPath` pointing into the repository, which would let a pull request run code on workstations. Each clone
  installs its own.
- It calls the installed command by its full path, never a script of the repository. It blocks the commit on any
  non-zero exit, and checks the index git gives it (`GIT_INDEX_FILE`, a temporary one for `git commit <path>`).
- **`gitleaks` is installed separately** (a package manager, or the organisation's internal packages). The factory does
  not download it. `hook install` checks for it and, when it is missing, says how to get it and installs nothing. If it
  disappears later, or the command itself is uninstalled, the hook blocks the commit and says why.
  `soc-factory hook uninstall` removes it.
- It never overwrites an existing hook. It refuses when `core.hooksPath` is set to anything but the clone's own hooks
  directory: elsewhere, git would ignore the hook, and installing there would reach other repositories.
- `doctor` warns, without failing, when git would not run the factory's hook in this clone.

## Consequences

- Failures show up before the push, and `--staged`, with or without the hook, gives rule 3 a first tool. The rule
  stays partly unmet, and the security baseline must keep saying so: running it is voluntary.
- The local result can differ from CI: another `gitleaks` version, a default branch not fetched recently, `deps` and
  `sast` absent. The output names the version used and the base commit.
- A pass can rest on suppressions the repository itself contains (`.gitleaksignore`, `.gitleaks.toml`,
  `gitleaks:allow`, `.gitattributes` with `-diff`), which no owner has reviewed yet at that point. The result names those files when they exist.
  [guardrails/github](../../guardrails/github/README.md) records the same limit for CI.
- The checks need a way to read staged and committed content; the Unicode check and `ruff` read the working copy today.
- The check logic then has two callers, the command and the CI actions. They must share the same scripts, or the two
  will drift apart.
- The factory skill and the adapters can tell an agent to run it before pushing. That is advice to the agent, not
  enforcement.

## Open questions

- **A `commit-msg` hook** that checks the factory trailers as the commit is written.
- **A repository without the factory installed:** refuse, or run the checks that need no option.
- **Order** relative to the remaining steps of ADR 0002.
