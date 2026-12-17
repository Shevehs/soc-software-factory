# 0001. Third-party dependencies and package index

Status: accepted (2026-12-12), amended 2026-12-14 (`doctor` and GitHub, below)

## Context

The first scripts were written with the standard library only and no network access, so the
installer runs on a bare workstation. In an organisation, packages normally come from an internal
index (Artifactory, Nexus), so this restriction has no security benefit and limits the tooling.

## Decision

- Third-party dependencies are allowed in scripts and CI actions, declared in `pyproject.toml` and
  pinned to an exact version (hashes where the index supports them).
- The package index is configurable (`PIP_INDEX_URL`, `pip.conf`, or the `index-url` input of the
  actions), never hard-coded. The default is pip's own configuration.
- Kept as rules: no telemetry, and no network access the user did not configure, except `doctor`, which
  calls GitHub for a repository whose `origin` is on github.com (below). `install`, `update` and `verify`
  make none; `init --push`, `github-setup`, `sync` and `upgrade` use it only when asked.
  `doctor` calls GitHub, through `gh` and on github.com only, when `origin` is on github.com and the level
  is not starter, unless `--offline` is given. A `doctor` that cannot reach GitHub then fails rather than
  passing quietly; with `--offline` it says the ruleset was not checked. This changes `doctor` for
  existing users: without `gh`, or not logged in, a run that used to pass now fails until they log in or
  add `--offline`.
- The Python floor for the scripts (3.9 today) is a separate decision, to confirm against what the
  organisation deploys.

## Consequences

- `lint-python` can run in a closed network through an internal mirror.
- Third-party actions and images (gitleaks, OSV-Scanner, `actions/*`) still need GitHub and the container registry,
  or a mirror of them. Not solved here.
- Every new dependency is a reviewed change (rule 3 applies to this repository too).
- Amendment (2026-12-14): the ruleset and the second C3 reviewer live only on GitHub, and a `doctor` that
  did not check them unless asked left the main control unverified by default. The maintainer judged that
  GitHub is reachable wherever the factory is used; `--offline` covers the machines where it is not.
