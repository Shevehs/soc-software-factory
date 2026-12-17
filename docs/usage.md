# Using soc-factory in a repository

Installing the command and the first run are in the [README](../README.md#install-the-command). This page has the
details.

## What `init` does

`init` installs, optionally commits on a branch (`--commit`) or pushes it and opens the pull request (`--push`),
and prints what comes next. With `--commit` or `--push`, it refuses before writing anything if the index holds staged files, the branch name is
invalid or taken, or `--push` has no `origin`. Both need `--assisted`: `none` if no agent helped, else the agent and its level, D0 to D2 (`codex/D2`); the commit
also carries `Change-Class: C3`. In an empty repository it first creates `main`, because otherwise the first branch you
push becomes the default branch and no pull request can be opened. It makes no network access unless you pass `--push`.

## Options

| Option of `install` / `init` | Effect |
| --- | --- |
| `--harness claude-code\|codex\|copilot\|genie-code` | Coding agent to write for: adapter file (`CLAUDE.md`, none for Codex, `.github/copilot-instructions.md`, none for [Genie Code](../harnesses/genie-code/README.md)) and the `/soc-factory`, `/specify-change`, `/plan-change`, `/check-dependency`, `/fix-finding` and `/crypto-inventory` skills (not for Genie Code). In a terminal, `init` asks for the agent when this option is left out. Claude Code and Copilot also get the `review-change` sub-agent and a command guard (Claude Code [with settings](../harnesses/claude-code/README.md), Copilot [as a hook](../harnesses/copilot/README.md)). |
| (default) | The CI actions and their scripts are copied into `.github/` of the target: the target does not need access to this repository. Because the checks then live in the repository they check, a pull request could edit them: keep CODEOWNERS on `/.github/` and the ruleset (standard level; `doctor` checks both). |
| `--pinned-actions` | The workflow calls this repository at a pinned commit instead (`--sha` and `--factory-repo` default to where the command comes from, for a command installed from GitHub; the repository must be reachable from the target's Actions). |
| `--level starter` | Only the secrets, Unicode and trailer checks, and the project's tests when there are some ([below](#the-projects-tests)); read-only permissions: a first try, no CODEOWNERS or ruleset needed. Default `standard`. |
| `--with-codeowners <org>` | `.github/CODEOWNERS` with teams `code-owners`, `test-owners`, `security-owners` under that org (they must exist). |
| `--codeowner @user` (or `@org/team`) | `.github/CODEOWNERS` with that single owner on every rule. Fine for a test repository, not for real use. |
| `--profile python` | Uniform `ruff.toml` and `Makefile` (`make check`), a lint step in the CI, both files protected like tests. |
| `--scaffold <package>` | With a profile, for a **new** repository: `pyproject.toml`, `src/<package>/`, `tests/`, `.gitignore`. |
| `--python-target py311` | Python target of the profile (default `py311`). |
| `--no-ci` | Skip the workflow. |

The Python profile is described in [assets/profiles/python/README.md](../assets/profiles/python/README.md).

With Claude Code or Copilot (not tried with Copilot), the installed `AGENTS.md` asks the agent to run `review-change`
before it opens or updates a pull request. You can also ask for it ("have review-change review this change"). Pass it the
request, the approved plan, the change class and the diff: it runs no command, so it sees only that and the files.

## Setting up with your agent

After `init`, `/soc-factory setup` (`$soc-factory setup` in Codex; not for Genie Code) finishes the installation. Before
the push, the agent reports what would block pull requests in an existing repository: tests that cannot run in CI, lint
errors, secrets in the history, invisible Unicode, paths without a code owner. It drafts the `TODO` sections of
`AGENTS.md`. It asks before it runs the repository's code or changes anything. This is advice from an agent, not a
check: `doctor` and CI remain the checks.

## The project's tests

If `tests/` holds Python test files, CI runs them, with nothing to configure: it installs `requirements.txt` and a
packaged `pyproject.toml`, then runs pytest when the tests need it and `unittest` otherwise. The Python version is the
one in `.python-version`, else the lowest `requires-python` allows, else the profile's (3.11); `update` reads it again. A run that finds no test
fails. An existing installation gets this at its next `update`. `--no-tests` (at `init` or `update`) turns it off and
is remembered. What it cannot run: [known limits](../guardrails/github/README.md#known-limits).

## Existing files and the lock file

Everything is written as files you review in the pull request. Existing files are never overwritten: the new
version is written next to them as `<file>.factory-new` and the command exits with code 2. `.factory/lock.json`
records the installed version and a hash of every file: `verify` lists missing or modified files, and `update`
rewrites only the files you did not modify.

To keep your own version of a file (your `AGENTS.md`, your CODEOWNERS), merge what you want from the `.factory-new`
file, delete it, then run `soc-factory update --keep AGENTS.md`. There is no conflict again until the factory's version
of it changes. `verify` still lists it as modified and `doctor` warns, because it differs from the factory's file.

## What `doctor` fails on

- The workflow, a copied check or the command guard differs from what the installed command ships. This does not rely on the lock file,
  which a pull request could edit together with the check. `require: "false"` for the trailers is a
  warning. Removing the `deps` or `sast` step fails like
  any other edit, and `doctor` also warns that the scan is missing. Every other edit fails, including
  ones [guardrails/github](../guardrails/github/README.md) describes (a guard on forks, another runner, actions pinned
  by SHA, another tool): there is no way yet to accept them. Put your own CI steps in another workflow. After `soc-factory upgrade`, run `soc-factory update` if the checks changed.
- A `.factory-new` file is left, a file of the factory was never installed, or an installed file is missing.
- At the standard level with CI: there is no CODEOWNERS file, or a protected path has no specific code owner.
- The Claude Code settings do not run the command guard, or lack the sandbox or a denied secret file.
- For Copilot: a repository settings file sets `disableAllHooks`, or cannot be read.
- The lock file is missing or the installed files cannot be rebuilt from it, the repository was installed by a newer factory version, or the lock file says no CI while guardrail files are present.
- When it checks GitHub: the ruleset is missing, differs or cannot be read. It checks the repository of `origin` when
  that is on github.com and the level is not starter, or the one given with `--repo`; `--offline` skips GitHub.

It also warns when the `deps` or `sast` step was removed from the workflow (standard level with CI; the starter level
has neither; `soc-factory update --restore` puts it back), and, when it checks GitHub, when no
ruleset on the default branch asks for a second reviewer (two approvals, or one approval plus a required reviewer team).

It also warns, without failing, when files were modified locally, the workflow calls a pinned factory repository
(check that it is yours), the workflow does not require trailers, the project's tests are not run in CI, the install
has no CI (`--no-ci`), `AGENTS.md` still has TODO sections, checks are vendored at the starter level, or git runs no
pre-commit hook. It exits 1 when something fails, 0 otherwise.

It trusts the options recorded in the lock file (level, profile, pinned repository and commit, no CI, code owner):
a pull request that changes them changes what is compared, so keep an owner on `/.factory/`. `doctor` runs on a workstation: it is not a CI check.

## Checking before a commit

```bash
soc-factory check --staged
```

```bash
soc-factory hook install
```

`check --staged` looks for secrets and invisible Unicode in the staged files (whole files, copied out of the index; the
`.gitleaks.toml` and `.gitleaksignore` of the index are passed to gitleaks, and `gitleaks:allow` comments are
honoured). A `.gitleaksignore` entry copied from a CI report starts with a commit id and does not match here: add the same entry
without it (`file:rule:line`). A scanner may
skip files it takes for binary. `hook install` makes `git commit` run it, in
this clone only; `hook uninstall` removes it. The hook
never runs a file of the repository, so install the command (`uv tool install`) before using it in a copy of the factory. **It is an aid, not a control:** `git commit --no-verify` skips it, and
`cherry-pick`, `revert`, `rebase` and merges create commits without it. CI remains what blocks.

The secret scan needs [gitleaks](https://github.com/gitleaks/gitleaks) on the workstation (macOS:
`brew install gitleaks`), 8.19 or later (tried with 8.30.1). CI pins 8.24.2, so results can differ. Without it the secret scan is reported
"not run", the command does not exit 0, and `hook install` installs nothing. A git client started from the desktop may have a
shorter `PATH` than your terminal and not find it; the hook then blocks the commit and says so.

## Updating a repository

`soc-factory sync` says which of the steps below comes next, and changes nothing (ADR 0005). It reads the files on the
default branch of `origin`, in a temporary copy, and the ruleset through `gh`. Exit code 0: nothing to do; 1: a step is
left; 2: something could not be checked. It needs a command installed from git to offer an upgrade;
run from a clone, or installed from a folder or a wheel, it reports that step as not checked and never exits 0.

After `soc-factory upgrade`, `soc-factory update` brings the target up to date, in a pull
request (add `--sha <commit>` with `--pinned-actions`). It refuses a repository installed by a newer version unless
you pass `--allow-downgrade`; until the first release all builds are `0.1.0-dev` and cannot be told apart this way.

A skill is installed as its whole folder, each file but its `TRIAL.md`. A skill or sub-agent that the factory no
longer ships, or a file that leaves a skill, is removed by `update` with the folders this leaves empty, unless you
edited it: an edited file is kept, reported, and yours from then on; a file you added to a skill's folder stays. `--without NAME` (at `init` or `update`, repeatable) opts out of one skill or
sub-agent the same way, and is remembered; other files cannot be opted out. There is no option to opt back in yet:
remove the name from `params.without` in `.factory/lock.json`, then run `update`.

`update` keeps the options chosen at install. To change them (add a code owner, move from starter to standard),
delete `.factory/lock.json`, run `soc-factory install` again with the new options, and merge any `.factory-new` file.

## Code owners and commit trailers

Without a CODEOWNERS option, write `.github/CODEOWNERS` yourself. Each of these needs a **specific** owner (`*` does
not count): `tests/`, `/.github/` (workflow, copied actions and scripts, CODEOWNERS itself), `/.factory/`, with
Claude Code and copied checks `/.claude/` and, with the Python profile, `/ruff.toml` and `/Makefile`. `doctor` names what is missing.

Every commit needs the trailers (`Factory-Assisted: none` is valid, with a class under a minimum: below);
`init --commit` adds them.

## The minimum class of a path

Some paths raise a change to at least a class. The factory's own, in every repository: the files that steer agents
and checks are C3 (sensitive): `/.github/`, `/.factory/`, `/.claude/`, `/.agents/`, `AGENTS.md`, `CLAUDE.md`. They
come with the check, in its `policy.json`. `.factory/policy.json`, installed empty, adds yours, such as detection
rules, in the patterns of CODEOWNERS; it cannot lower the factory's:

```json
{"class": "C3", "paths": ["detections/"]}
```

The trailer check reads the file **at the base** of the pull request: a pull request that edits it is checked against
the version before. When a pull request touches a listed path, **every** commit in it must declare a `Change-Class` at
or above that path's class, with or without an agent: a workflow edited by hand carries `Factory-Assisted: none` and
`Change-Class: C3`. A path that matches several entries takes the highest class. The list is a floor, not a
classifier: a sensitive change in a path nobody listed is caught only by the reviewer. Matching is case-sensitive, as
in git. The file takes effect from the pull request after the one that adds it. Once the lock file
lists it, a base without the file, or with an invalid one, fails the check.
`doctor` wants a specific code owner for it and says when it is invalid.

In the default install the check and its `policy.json` are copied into `.github/scripts/`, and CI runs the copy of the
pull request itself: a pull request that edits them is checked by its own version. Only the code owner of `/.github/`
stops that (`verify` reports the changed copy, but runs on a workstation). With `--pinned-actions` they stay in the
factory repository; a pull request can then only move the pinned commit, which is a C3 change under review.

Run by hand, `check_trailers.py --range` checks the minimum class only for a `BASE..HEAD` range; any other range skips
it, with a note.

## Removing the factory

No command does it. In this order:

1. On GitHub, take the `guardrails` check out of the `factory-guardrails` ruleset, and keep the rest of the ruleset:
   review and force-push protection still apply. Once the workflow is gone the check never reports, and a ruleset that
   requires it blocks every pull request.
2. In a pull request, delete `.github/workflows/guardrails.yml` and the other files listed under `files` in
   `.factory/lock.json`, then `.factory/` itself. Check each one first. Keep what is yours: the files of `--scaffold`
   (`pyproject.toml`, `.gitignore`, `src/`, `tests/`) are your project's, and a file that existed before the install, or
   that you have edited, such as `AGENTS.md` or `CODEOWNERS`, may hold your content. Also remove by hand what you merged
   from a `.factory-new` file, such as entries in `.claude/settings.json`.
3. In each clone where you installed the pre-commit hook, run `soc-factory hook uninstall` (before removing the
   command).
4. To remove the command from a workstation: `uv tool uninstall soc-software-factory`.

## What the ruleset is, and what stays manual

The ruleset ([default-branch.json](../guardrails/github/rulesets/default-branch.json)) is what actually **blocks** merging: one approval,
review by a code owner, approval by someone other than the last pusher, `guardrails` required, no bypass actor.
Without it the CI only reports. Use `github-setup`, **not** *Import a ruleset* in the web interface: on a test
repository the import silently left "Require review from Code Owners" off, which disables rule 4. Without `--apply`
it only compares and lists what would change; with `--apply` it creates the ruleset, or adds to it and tightens it, and
reads it back, failing if GitHub did not keep a setting. What the repository set itself in that ruleset is kept: extra
required checks, rules and branches, stricter values, settings the factory does not set. Two things are removed, and
listed, because they are holes in the protection: bypass actors and excluded branches. A release bot that relies on a
bypass stops working. One value is replaced: if the `guardrails` check is required from another app, it is set to
GitHub Actions, which runs it. Other rulesets and classic branch protection are not touched. Without `--repo`, the name is read
from `origin`, only when it is on github.com. Rulesets on private repositories need a paid GitHub plan.

With `--level starter`, skip `github-setup` and run `doctor` without `--repo`.

Stays manual:
- Decide who the code owners are, and create the teams for `--with-codeowners`.
- Accept a scan finding, if it must be: an entry in `.factory/scan-exceptions.json` with a reason, an owner and an
  expiry date, reviewed like any change to `.factory/` (ADR 0014; the file's format is proposed, not yet approved).
  `check_scan.py` refuses an entry without them; see the `deps` and `sast` rows of
  [guardrails/github](../guardrails/github/README.md).
- Complete `AGENTS.md`.
- With a ruleset and a single code owner, that owner's own pull requests cannot be merged: nobody else can give the
  code-owner review. Name a team or a second code owner, or have a second account author the pull requests.
- The ruleset asks for one approval. The second, security reviewer of a C3 (sensitive) change is not enforced.
