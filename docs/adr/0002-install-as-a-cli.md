# 0002. Install the factory as a command line tool

Status: accepted (2026-12-12). Step 1 (the package) is built; several agents per repository (step 3) and the first
release (step 4) are not. Progress on step 2 is noted under Order of work.

## Context

Setting up a repository means cloning this repository, running a script from the clone, pointing
`FACTORY_HOME` at it and going back and forth between the clone and the target. The two skills have
unrelated names (`factory-setup` in the clone, `factory` in the target). A first end-to-end try
showed the path is too long.

## Decision

### Install and use

- The factory is a Python package with no runtime dependency, providing one command, `soc-factory`,
  installed with `uv`: `uv tool install git+https://github.com/<owner>/soc-software-factory`.
- In the target repository, `soc-factory init --harness <agent>` installs the files and one skill
  (for each chosen agent, see below).
  The usual way after that is the agent opened in that repository:
  `/soc-factory setup | doctor | update` (`$soc-factory` in Codex). The skill stays thin: the logic
  is in the command.
- There are two installations, with different scopes:

  | What | Where | Scope |
  |---|---|---|
  | The `soc-factory` command (`uv tool install`) | the user's profile on the workstation | installed once, used for every repository |
  | The files and the `/soc-factory` skill (`soc-factory init`) | the target repository | that repository only, versioned and reviewed in a pull request |

  Nothing is written to the user's agent configuration (`~/.claude`, `~/.codex`, ...). A colleague who
  clones the target gets the files and the skill without installing anything; the command is only
  needed to run `doctor` and `update`.

### Checks are copied into the target by default

Without a clone there is nothing to pin, so today's `--vendor` becomes the default. The cost: the
checks then live in the repository they check, and a pull request can edit them and pass. This is
acceptable **only with** an active ruleset requiring code-owner review and specific owners on
`/.github/` and `/.factory/`. Without them the checks are advisory, and `init` and `doctor` must say
so. Pinning a commit of this repository stays available, but protects less than it seems: a pull
request can also edit the workflow that calls the pinned actions.

### Supply chain

- The documented install takes the head of `main`, so that nobody has to look up a commit. The commit is
  recorded, and can be chosen with `@<full commit SHA>`. Trade-off: it trusts whatever is on `main`, which is
  not protected while the repository is private on a free account. Before a team relies on it, protect
  `main` (ruleset) or publish releases; a tag alone is not enough, since it can be moved.
  (Note, 2026-12-14: the repository is now public and `main` has a ruleset.)
- The build backend is pinned exactly (ADR 0001): a source install runs it on the workstation.
- No `curl | sh` installer. Nothing is published to a public package index without a new decision.
- With an internal index, use `--default-index` (or `UV_DEFAULT_INDEX`), never `--index`: `--index`
  keeps public PyPI as a fallback, where anyone could register this name. The index must also not
  fall back to PyPI for it. `uv` does not read `pip.conf` or `PIP_INDEX_URL`.

### Life of an installed repository

The first point and the version check of `update` come with the package; the others can reach installed repositories
later:

- The command takes its version and commit from build metadata, never from the git repository that
  happens to surround it. The lock file gets a schema number.
- `update` refuses to go back to an older version unless asked explicitly.
- `update` removes retired files when unmodified (the old `factory` skill), and reports them otherwise.
- Profile, code owner, level and the list of agents can be changed without deleting the lock file.
- Upgrading takes two steps. `soc-factory upgrade` reinstalls the command at a commit (the one
  given with `--to`, otherwise the head of the default branch, which it prints), because
  `uv tool upgrade` does not move a commit-pinned install, and moves an unpinned one without showing the commits. Then `soc-factory update`, in a pull
  request. Nothing updates a repository by itself: changes to the checks are reviewed.
- `doctor` compares the installed checks with those shipped in the command, not only with the digests
  in the editable lock file.

## Where packages come from

| What is downloaded | From | Through Artifactory? |
|---|---|---|
| The factory's source, with `git+https://` | GitHub, with the user's git credentials | No |
| Its build dependencies | the configured package index (`UV_DEFAULT_INDEX`, `uv` config) | Yes, if configured |
| A Python interpreter, if `uv` needs one | Astral's mirror (`releases.astral.sh`) or GitHub releases by default, or a configured mirror | No, unless mirrored |
| `uv` itself | the organisation's software distribution | Depends |
| The factory as a built wheel, if an organisation publishes it to its internal index | that index | Yes |
| `ruff`, gitleaks, CI actions | index, container registry, GitHub | Depends on each (ADR 0001) |

So the default path does **not** serve the factory through Artifactory. An organisation that requires
it publishes the wheel to its internal PyPI repository, or mirrors the git repository. A wheel also
installs without a build step, offline.

### Hosting

The repository stays on a personal account for now and moves to the organisation's GitHub later.
Until then, neither its branch nor its tags are protected (private repository on a free account); see
"Supply chain" for what an install trusts.
(Note, 2026-12-14: the repository is now public and `main` has a ruleset.)

- No owner or host name may be built into the tool. Today the code only recognises and prints
  `github.com` addresses, to fix for GitHub Enterprise. Documentation that names the repository is
  updated at the move.
- The repository must use SHA-1 object ids: `uv` (0.11.16) cannot install from a SHA-256 git
  repository. It was converted from SHA-256 for that reason.
- Before the move, check on the organisation's side: which coding agents and CI actions are allowed, that `uv` and the package index
  are available on workstations, and that its plan enforces rulesets (Team or Enterprise for a
  private repository: moving to a free organisation protects nothing).
- The agent is the usual way to work after `init`, but every step (install, check, update) is also
  a command: no coding agent is needed to run the factory.

### Several agents per repository

A target repository can serve several agents (for example Claude Code and Codex in one team).

- Not built yet (one agent per repository today; a second `--harness` replaces the first):
  `init` accepts `--harness` more than once. Later, `update --add-harness <agent>` and
  `update --remove-harness <agent>` change the list; removing one retires its files like any other
  retired file (deleted if unmodified, reported otherwise).
- The lock file records a list. Each chosen agent gets its adapter file and its copy of the
  `/soc-factory` skill. `AGENTS.md` is common: its template must stop naming an agent, otherwise
  changing the list rewrites a file teams are expected to edit.
- CODEOWNERS covers the adapter and skill folders of every chosen agent (today: of the single one),
  and `doctor` checks that they have an owner (today it does not).
- Lock files written today hold one value: `update` reads it as a list of one.
- Commit trailers keep naming the agent that did the work, per commit.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Clone and script (today) | Too long: the friction this ADR answers |
| `curl \| sh` installer, as AI-DLC | Runs a downloaded script on security workstations |
| `pipx` | `uv` chosen by the maintainer; a wheel does not exclude `pipx` |
| `uvx` without installing | The commit must be repeated on every call, so the version is easy to lose |
| Single-file zipapp | No index or upgrade path |
| Organisation-level required workflow | Stronger than copied checks, but needs an organisation and plan; to revisit |

## Order of work

1. Package (assets, scripts, actions and templates shipped inside) with `soc-factory upgrade`, the
   version and commit taken from build metadata, a schema number in the lock file, the refusal to
   write over a newer install, checks copied by default, and a CI job that installs the built wheel
   outside the checkout.
2. One `/soc-factory` skill; remove `factory-setup`, `factory.py setup` and `FACTORY_HOME`, and
   retire the old files in installed repositories. Done: the skill only exists once `init` has run, so `init` asks
   in a terminal for the options left out.
3. Several agents per repository, and reconfiguration without deleting the lock file. Remove the
   `github.com` assumption and the agent name in the `AGENTS.md` template.
4. First release.

The package comes first: the lock file records what was installed, so a later command can migrate
it. The one thing a later release cannot fix is an older command writing over a newer install, hence
the refusal in step 1.

## Consequences

- `uv` must be available on workstations (not yet checked with the teams).
- Releases have to be cut and maintained. Fixes to copied checks only reach a repository when someone
  runs `update`: who announces security fixes is to be defined.
- `python3 scripts/factory.py` keeps working from a clone, for people who develop the factory.
