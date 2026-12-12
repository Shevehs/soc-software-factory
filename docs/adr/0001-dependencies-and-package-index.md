# 0001. Third-party dependencies and package index

Status: accepted (2026-12-12)

## Context

The first scripts were written with the standard library only and no network access, so the
installer runs on a bare workstation. In an organisation, packages normally come from an internal
index (Artifactory, Nexus), so this restriction has no security benefit and limits the tooling.

## Decision

- Third-party dependencies are allowed in scripts and CI actions, declared in `pyproject.toml` and
  pinned to an exact version (hashes where the index supports them).
- The package index is configurable (`PIP_INDEX_URL`, `pip.conf`, or the `index-url` input of the
  actions), never hard-coded. The default is pip's own configuration.
- Kept as rules: no telemetry, and no network access the user did not configure. `install`, `update` and
  `verify` make none; `init --push`, `github-setup`, `doctor --repo` and `upgrade` use it only when
  asked.
- The Python floor for the scripts (3.9 today) is a separate decision, to confirm against what the
  organisation deploys.

## Consequences

- `lint-python` can run in a closed network through an internal mirror.
- Third-party actions (gitleaks, CodeQL, `actions/*`) still need GitHub and the container registry,
  or a mirror of them. Not solved here.
- Every new dependency is a reviewed change (rule 3 applies to this repository too).
