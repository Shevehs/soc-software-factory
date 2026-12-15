# 0013. Split the installer into a package

Status: accepted (2026-12-15). Built: steps 1 to 4 and the whole skill folders (pull requests 63 to 67). The
choices the proposal left open are settled at the end.

## Context

`scripts/factory.py` is 1,889 lines. It holds every command (`init`, `install`, `update`, `upgrade`, `verify`,
`doctor`, `sync`, `check`, `hook`, `github-setup`), the lock file (`.factory/lock.json`, the record of what
was installed and its digests), the rendering of the installed files, the rules for each coding agent, the
Python profile and the GitHub calls.

Three more scripts belong to the command, not to the checks: `doctor.py`, `sync_report.py` and
`local_check.py` (behind `check --staged` and the git hook). The command loads them by putting `scripts/` on
the import path. `doctor` and `sync_report` are handed the whole `factory` module and reach into it: 47 of its
names between them.

The tests import `factory` from `scripts/`. They replace parts of it during a test in 35 places
(`mock.patch.object`, 11 different names of `factory`, among them `PACKAGED`), and read `factory.ROOT` and
`factory.ALL_SCRIPTS`.

The installed package (the wheel) is assembled from loose files by `pyproject.toml`: `scripts/factory.py`
becomes `soc_factory/factory.py`, the command is `soc_factory.factory:main`, and everything the command copies
or runs goes under `soc_factory/data/`. That is the scripts and `policy.json`, `assets`, `guardrails`, two of
the agent folders, the GitHub actions the workflow calls, `VERSION`, and `COMMIT` written by `hatch_build.py`.
`factory.py` tells a package from a clone by the presence of `data/VERSION` (`PACKAGED`), and finds the
shipped files from there (`ROOT`).

What must hold whatever the split:

- **The checks stay standalone.** `check_unicode.py`, `check_trailers.py`, `check_protected_tests.py`,
  `run_tests.py` and `policy.json` are copied into repositories by default and run there as `python3 -I`, with
  the standard library only. They cannot import the package.
- **Assets are files, installed unchanged.** Skills, sub-agents, templates, profiles and the agent guard are
  read and written as they are; reviewers read them as files.
- **The split adds no runtime dependency and keeps Python 3.9.** The package declares none today; [ADR
  0001](0001-dependencies-and-package-index.md) allows them, but adding one is a separate, reviewed change.
  3.9 is the current floor (`requires-python`, CI on 3.9 and 3.13), which ADR 0001 leaves to be confirmed.
- **`python3 scripts/factory.py` keeps working from a clone** ([ADR 0002](0002-install-as-a-cli.md)). A git
  hook installed from a clone runs that path. The command also refuses to install the factory into itself by
  finding that file.

## Decision

**1. A package for the command; the shipped files stay where they are.**

```
src/soc_factory/
  __main__.py          python -m soc_factory
  cli.py               the parser and main(); the commands that only pass on (check, sync, hook, doctor)
  errors.py            FactoryError, clean()
  paths.py             PACKAGED, ROOT, read_source, own_command, cli() (how to name the command in a
                       message), checks_on_path() (puts the shipped checks on the import path)
  copies.py            what is copied: the workflow's path, the copied actions and scripts, action_ref
  profiles.py          the Python profile: test detection, the tests job, lint exclusions, profile files
  options.py           validate, params_from_args, checkout_warnings, the questions
  render.py            the rendered files: render, the workflow, CODEOWNERS, the repository's policy path
  integrity.py         digests, check_dest, write, the state of an installed check or workflow
  lockfile.py          the lock file: load, save, schema, version_key
  installer.py         sync, retire; install, update, verify, upgrade
  init.py              init and its questions, trailers and commit steps
  harnesses/           __init__.py (agents, skills, sub-agents), claude_code.py, copilot.py
  integrations/        the outside tools: git.py (git calls, holds_secret; origin, current repository,
                       source_ref, install_record), github.py (gh_api, rulesets, drift, github-setup)
  diagnostics/         doctor.py, sync_report.py, local_check.py
scripts/               the standalone checks, and factory.py as a short entry for a clone
```

Built in step 3 with these names (amended 2026-12-15): `lockfile` and `options` instead of `lock` and
`params`, which locals of the same name would hide (the parser of `init` is `init_parser` for the same
reason); one `profiles.py` while Python is the only profile; `copies.py` to break an import cycle between
`render` and `profiles`; `holds_secret` in `git.py` for the same reason; `git.py` and `github.py` in
`integrations/`, where later outside tools go. `cli` imports `init`, which imports `cli` only inside the one
function that needs its parser.

- **`doctor.py`, `sync_report.py` and `local_check.py` leave `scripts/`** for `diagnostics/`, and stop
  being shipped as scripts. They import what they use instead of receiving the `factory` module.
- **The checks stay in `scripts/`** and are shipped as today. `doctor` and `local_check` import the ones they
  need (`check_protected_tests`, `check_trailers`, `check_unicode`) by name: `diagnostics/__init__.py` calls
  `paths.checks_on_path()`, which puts the folder the installer copies them from on the import path. Never a
  second copy in the package.
- **Each path constant lives with the module that installs the file**: the lock path in `lockfile.py`, the
  repository's policy in `render.py`, the agent files in `harnesses/`, the ruleset in
  `integrations/github.py`, the copied files in `copies.py`, the profiles in `profiles.py`.
- **`PACKAGED` and `ROOT` are read as `paths.PACKAGED` and `paths.ROOT`**, never copied by
  `from .paths import ROOT`: a copy would not see a test that changes them.
- **The agent folders and profiles are thin code that reads files.** Settings, hooks, the guard and profile
  files stay in `harnesses/`, `guardrails/` and `assets/profiles/`. Codex and Genie Code get a module only
  when something is installed for them.
- **No module for the policy.** The checks read `policy.json` themselves (ADR 0012); the command installs the
  repository's empty file, and `doctor` validates it with the check's own parser.
- **Modules short enough to read whole**, about 400 lines as a guideline; no test enforces it.

**2. The packaging follows.** The command becomes `soc_factory.cli:main`. `pyproject.toml` maps
`src/soc_factory` into the wheel and lists the three scripts that moved out of `scripts/`.
`scripts/factory.py` puts `src/` on the import path and calls `cli.main`; run from the clone, `paths.PACKAGED`
is false and `paths.ROOT` is the clone root, which a test checks. An editable install (`pip install -e .`)
keeps copying the package, as it did before: hatchling replaces an empty editable mapping with the wheel's,
and only a build hook could change that. Development runs `python3 scripts/factory.py`. (Amended 2026-12-15,
step 2: the first text asked an editable install to read the clone.)

**3. The shipped folder is renamed `toolkit/`.** Inside the wheel, `soc_factory/data/` becomes
`soc_factory/toolkit/`: it holds what the command copies or runs, not data the command keeps. The `PACKAGED`
test, `hatch_build.py` and the table of the wheel's files in `tests/test_build.py` change with it. Nothing
outside the wheel uses the name, and installed repositories hold no path into the package, so nothing
migrates. (Built in step 4.)

**4. In steps, each a pull request that changes no behaviour:**

1. Two tests first: the wheel holds the expected files (the test reads `pyproject.toml` as text, since
   `tomllib` needs Python 3.11), and nothing in `scripts/` imports `soc_factory` except the
   entry for the clone.
2. The skeleton: `src/soc_factory/` with `paths.py` and `cli.py`, the entry script, the command name. The code
   still sits in one module.
3. The moves, module by module in the order of the layout above, `diagnostics/` last; each test's replacement
   moves to the module that owns the name.
4. The rename to `toolkit/`.

The tests change only where a name moved; what they assert stays the same, except the wheel's mappings.

**5. A skill is installed as its whole folder, right after the split.** Before it, only `SKILL.md` was
installed, and only `SKILL.md` retired when a skill was dropped. The installer copies every file of the
skill's folder except `TRIAL.md` (the trial record kept in the factory), and the lock lists each one. When a
skill is dropped, or a file leaves it, `update` applies the existing rule to every file: it removes each file
the lock recorded and nobody changed, keeps a file that was edited (an added file is not in the lock, so it
stays), and forgets a file already deleted. Two things change: `is_asset` covers every file of a skill folder,
not only `SKILL.md`, and the removal of empty folders goes up through nested subfolders, where it used to
remove only the file's own folder. Scripts in a skill follow the rules of the checks: standard library, run as
`python3 -I`, tested in `tests/`. The installed folders sit under `.claude/`, `.agents/` or `.github/`, which
every repository holds to C3, the highest change class ([agent contract](../agent-contract.md)). Built in pull
request 67, which also refuses a file that is not UTF-8 text: the installer copies text only.

## Consequences

- One module per concern; `doctor` and `sync` stop depending on the inside of the installer.
- A long series of moves, reviewed by comparing each function before and after.
- Updated with the steps: `pyproject.toml`, `hatch_build.py`, the header of the installed workflow (it names
  `scripts/factory.py`), `AGENTS.md`, `README.md`, `assets/templates/README.md`. A pull request touching
  `AGENTS.md` or `/.github/` needs `Change-Class: C3` on every commit.

## Choices settled (2026-12-15)

The maintainer settled choices 1 to 4 and left choice 5 to the author:

1. **`src/soc_factory/`**, not `soc_factory/` at the root: the tests import the package as installed, never
   the clone by accident.
2. **`python3 scripts/factory.py` stays** as the clone's entry: ADR 0002 promises it, hooks installed from a
   clone run that path, and under `python3 -m soc_factory` a hook would record `__main__.py` as the command.
3. **`toolkit/`** for the folder of shipped files, instead of `data/`. Also weighed: `shipped/`, `parts/`,
   `kit/`, and `factory/`, which repeats the package name and clashes with `factory.py` during the moves.
4. **Whole skill folders right after the split**, as the first change of behaviour.
5. **A test replaces a moved name in the module that owns it.** Re-exporting the old names from `cli` would
   keep the tests unchanged, but a replacement there would not reach the code that uses the name.
