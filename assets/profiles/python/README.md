# Profile: python

Uniform lint configuration, commands and (optionally) directory layout for Python repositories.

| File | Installed as | When |
| --- | --- | --- |
| `ruff.toml.tmpl` | `ruff.toml` | always |
| `Makefile.tmpl` | `Makefile` | always; `make check` = lint + format check + tests |
| `scaffold/**/*.tmpl` | `pyproject.toml`, `src/<package>/`, `tests/`, `.gitignore` | only with `--scaffold <package>` (new repositories) |

Install: `soc-factory init --profile python [--scaffold mypkg] [--python-target py311] ...`

- **Existing repository**: the CI lints only the files changed by the pull request (`scope: changed`), so
  legacy code does not block every PR. Folders are never moved.
- **New repository**: `--scaffold` creates the layout and CI lints everything (`scope: all`).
- `make check` needs ruff installed locally, lints the whole repository (CI lints only changed files on an existing
  repository) and needs a `tests/` directory. An existing `ruff.toml` or `Makefile` is kept, and the new version is
  written as `.factory-new`.
- `ruff.toml` and `Makefile` are listed as protected files: a PR that changes them needs a specific CODEOWNERS owner.
- Tool: ruff (lint and format), pinned in the workflow. Replace it with the organisation's tool by editing
  `lint-python/action.yml` (in `.github/factory/actions/` of the target, or in the factory with `--pinned-actions`)
  and the Makefile; the interface (`make check`) stays the same. `doctor` then fails on a copied action, and there is no
  way yet to accept the edit ([known limits](../../../guardrails/github/README.md)).
- Pins (ruff, pytest, `actions/setup-python`) are constants in `src/soc_factory/profiles.py`, so a bump is a code
  change. Not decided: moving them to a data file in this folder, so that a bump changes data only; to weigh when a
  second profile is added.

Source files end in `.tmpl` so tools do not parse unrendered templates; `__PACKAGE__` in a path is replaced by the package name.
