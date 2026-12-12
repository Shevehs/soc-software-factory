# 0002. Install the factory as a command line tool

Status: proposed

## Context

Setting up a repository means cloning this repository, running a script from the clone, pointing
`FACTORY_HOME` at it and going back and forth between the clone and the target. The two skills have
unrelated names (`factory-setup` in the clone, `factory` in the target). A first end-to-end try
showed the path is too long.

## Decision

- The factory is a Python package providing one command, `soc-factory`, installed with `uv`:
  `uv tool install git+https://github.com/<owner>/soc-software-factory@<tag>`.
- In the target repository, `soc-factory init --harness <agent>` installs the files and one skill.
  Everything after that happens in the agent opened in that repository:
  `/soc-factory setup | doctor | update` (`$soc-factory` in Codex).
- There are two installations, with different scopes:

  | What | Where | Scope |
  |---|---|---|
  | The `soc-factory` command (`uv tool install`) | the user's profile on the workstation | installed once, used for every repository |
  | The files and the `/soc-factory` skill (`soc-factory init`) | the target repository | that repository only, versioned and reviewed in a pull request |

  Nothing is written to the user's agent configuration (`~/.claude`, `~/.codex`, ...). A colleague who
  clones the target gets the files and the skill without installing anything; the command is only
  needed to run `doctor` and `update`.
- The CI checks are copied into the target by default (today's `--vendor`), since there is no clone
  to pin. Pinning a commit of this repository stays available with `--factory-repo` and `--sha`.
- Releases are tagged. The lock file records the version that installed each repository.
- No `curl | sh` installer. Nothing is published to a public package index without a new decision.

## Where packages come from

| What is downloaded | From | Through Artifactory? |
|---|---|---|
| The factory's source, with `git+https://` | GitHub, with the user's git credentials | No |
| Its build and runtime dependencies | the configured package index (`UV_INDEX_URL`, `uv` config) | Yes, if configured |
| The factory as a built package, if an organisation publishes it to its internal index | that index | Yes |
| `ruff`, gitleaks, CI actions | index, container registry, GitHub | Depends on each (ADR 0001) |

So the default path above does **not** serve the factory through Artifactory. An organisation that
requires it publishes the wheel to its internal PyPI repository, and users run
`uv tool install soc-software-factory --index <internal index URL>`. A mirror of the git repository
is the other option.

## Consequences

- `assets/`, `scripts/`, the actions and the templates must be shipped inside the package.
- `factory-setup`, `factory.py setup` and `FACTORY_HOME` disappear.
- `uv` must be available on workstations (not yet checked with the teams).
- Releases have to be cut and maintained; a repository upgrades with `uv tool upgrade` (or
  reinstalls a newer tag), then `soc-factory update` in a pull request.
- `python3 scripts/factory.py` keeps working from a clone, for people who develop the factory.
