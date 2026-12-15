# AGENTS.md

Index for coding agents working in this repository (soc-software-factory).

## Hard rules

- Work on a branch; changes reach `main` through a pull request only. Never approve or merge.
- Do not invent decisions on behalf of the maintainers: ask when in doubt.
- Every commit carries the factory trailers, in its last paragraph (see `guardrails/github/README.md`);
  `Factory-Assisted: none` when no agent helped:
  `Factory-Assisted: <tool>/<D0..D4>`, `Change-Class: C1|C2|C3`, optional `Ticket: ABC-123`.
  A pull request touching `/.github/`, `AGENTS.md` or `CLAUDE.md` needs `Change-Class: C3` on every commit,
  `Factory-Assisted: none` included (the paths in `scripts/policy.json`).
- Repository language: English. Some research notes in `docs/research/` are in French.

## Commands

```bash
python3 -m unittest discover -s tests -v      # unit tests of scripts/ and src/soc_factory/
python3 scripts/check_unicode.py              # invisible / bidi Unicode in tracked files
python3 scripts/factory.py --help             # init, install, update, upgrade, verify, doctor, sync, check, hook, github-setup
uv build                                       # the soc-factory package (pyproject.toml, hatch_build.py)
ruff check . && ruff format --check .         # ruff 0.17.7, as in CI
```

## Layout

- `src/soc_factory/` the installer (`soc-factory`), one module per concern (`diagnostics/`: doctor, sync and
  check --staged; `harnesses/`: what each coding agent gets; `integrations/`: git and GitHub); `scripts/`
  guardrail checks, and `factory.py`, which runs the installer from a clone; `tests/` their tests
- `.github/actions/` composite actions called by code repositories; `.github/workflows/ci.yml` this repository's CI
- `guardrails/github/` how GitHub enforces the security baseline (workflow, CODEOWNERS, ruleset); `guardrails/agents/` the
  command guard run by coding agents; `harnesses/` per coding
  agent configuration
- `assets/` skills, sub-agents, templates, language profiles (`profiles/python`), registry (`STATUS.md`)
- `docs/` reference and research notes; `docs/adr/` decisions; `bench/` trial cases run by hand with
  the real model (guardrail test bench planned)

Some documents live only in local working copies (excluded from Git): do not link to them from tracked files.
