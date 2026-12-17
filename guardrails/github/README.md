# guardrails/github — CI guardrails for code repositories

Composite actions (`.github/actions/*`, GitHub requires them there) that a code repository
calls from one `guardrails` job. Scripts live in `scripts/`, with tests in `tests/`.

| Action | Socle rule | Default tool | Swappable |
|---|---|---|---|
| `secrets` | 3 (full history of the pull request and its base) | gitleaks | yes |
| `deps` | 3 (every known vulnerability of a locked dependency, whole repository) | OSV-Scanner, image pinned by digest; results read by `scripts/check_scan.py` | yes |
| `sast` | 3 (medium or high findings in the changed Python files; every file with `scope: all`) | Bandit, exact version pinned; results read by `scripts/check_scan.py` | yes |
| `unicode` | 3 (invisible / bidi Unicode) | `scripts/check_unicode.py` | — |
| `protected-tests` | 4 (precondition: a specific CODEOWNERS rule, read at the base revision, covers every touched existing test) | `scripts/check_protected_tests.py` | — |
| `trailers` | 6 (D3/D4 matrix) and 8 (trailers) | `scripts/check_trailers.py`, which reads the allowed pairs and the factory's minimum class per path from `scripts/policy.json`, and the repository's from `.factory/policy.json` at the base | — |
| `lint-python` | uniform lint (profile `python`, not a socle rule) | ruff, exact version pinned | yes |
| `tests` | the project's Python tests (not a socle rule), in their own read-only job | `scripts/run_tests.py`: pytest (pinned) or unittest | yes |

Replacing a tool with the organisation's own means replacing one `action.yml`; the caller
workflow does not change.

## Commit trailers

```
Factory-Assisted: claude-code/D2     <tool>/<D0..D4>, or "none"
Change-Class: C3                     C1 | C2 | C3, required unless Factory-Assisted is "none" (see below)
Ticket: SEC-123                      optional, key format checked when present
```

Rule 6 is enforced here: D3 (background agent) allows C1 (minor) and C2 (standard) only, D4 (scheduled loop) allows C1
only. In commit lines, write the code only: `C3 (sensitive)` is refused.

Minimum class (ADR 0012): when a pull request touches a path listed in `scripts/policy.json` (the files that steer
agents and checks, C3) or in the repository's `.factory/policy.json`, every commit must declare a `Change-Class` at or
above it, `Factory-Assisted: none` included. The repository's paths are read at the base of the pull request. Run by hand,
`--range` must be `BASE..HEAD` for this part: any other range skips it, with a note.

Matching is case-insensitive and looks at every body line, not only the last paragraph, so a
following `Co-Authored-By` paragraph cannot hide the trailers. The price: a prose line that starts
with `Factory-Assisted:`, `Change-Class:` or `Ticket:` is always read as a trailer. Indented lines are not.

## Adopting it in a code repository

The steps (install, pull request, ruleset) are in the [root README](../../README.md#use-it-in-a-repository-new-or-existing).
By hand instead of the installer: copy `templates/guardrails.yml` to `.github/workflows/` (replace `OWNER`, pin
`<SHA>`), copy `codeowners/CODEOWNERS.template` to `.github/CODEOWNERS` with real owners, then apply
`rulesets/default-branch.json` **through the API** (see "Known limits").

Reaching this repository from the code repositories is needed only with `--pinned-actions` or the by-hand setup; the
default install copies the actions and scripts into the repository. When it is needed:

- **Public repository**: works as is, unless the organisation restricts which actions may run
  (Settings > Actions > General).
- **Private or internal copy inside the org**: enable "Accessible from repositories in the
  organization" in the repository's Actions settings. No second checkout is needed, as the scripts
  travel with the composite action.

## Known limits

- `soc-factory doctor` accepts no edit of the installed workflow but `require: "false"` for the trailers (a warning).
  Removing `deps` or `sast`, and the other edits this page suggests (pinning third-party actions, another tool in an
  `action.yml`), make it fail: there is no way yet to accept a reviewed variant.
- `tests` is installed when `tests/` holds Python test files, and `guardrails` then fails unless it passed. It stops
  after 15 minutes. It installs
  `requirements.txt`, and the package (or, without a build system, the dependencies) of `pyproject.toml`, on the
  runner's Python. It uses pytest where `unittest` would pass over tests.
  The Python version is written into the workflow from the repository (`.python-version`, else `requires-python`, else
  the profile's): change it there and run `update`. Tests that need a
  database, a secret, a private package index, several Python versions or dependencies listed elsewhere (optional
  groups, lock files) fail: turn it off with `--no-tests`. A pull request can still weaken the run through the
  project's own test settings (which files pytest collects, for instance); a pytest run where every test is skipped
  passes. Turning it back on after `--no-tests` needs a new install.
- The guardrails workflow can itself be edited by a PR. Protection relies on CODEOWNERS entries for
  `/.github/` (and `scripts/` in this repository) and on the owning team existing; an organisation-level
  required workflow is stronger.
- The installed workflow sets `require: "true"` (the action's own default is `false`, which only validates trailers
  that are present: found on a test repository, where a commit without trailer passed). Commits from bots or the
  GitHub web editor carry no factory trailers: set `require: "false"` in the workflow unless those are exempted.
- **Importing `rulesets/default-branch.json` through the web interface is not reliable.** On a private test repository
  (2026-12-12) the import was accepted but left `require_code_owner_review` at `false` although the file says `true`,
  which disables rule 4. A `PUT` through the API with `true` kept the value. Use
  `soc-factory github-setup --repo OWNER/REPO [--apply]`: it compares the repository's ruleset with
  `rulesets/default-branch.json` (name, target, enforcement, conditions, empty bypass list, every rule parameter)
  and, with `--apply`, creates it, or adds to and tightens it, through the API and reads it back. The repository's own
  settings are kept; bypass actors and excluded branches are removed.
- The default test patterns of `protected-tests` are a heuristic (`--pattern` overrides them); a
  catch-all CODEOWNERS rule (`*`) deliberately does not count as ownership of a test.

- Trailers are declared by the author. CI checks their format and consistency, never whether an
  agent was really used, and a class declared too low is not detected.
- Squash-merge drops intermediate commit trailers: keep them in the squash message or the PR body.
- Rule 4 is only enforced through the ruleset's code-owner review; the script checks that the
  review can happen.
- Homoglyphs are not detected by `unicode`, nor is UTF-16 without a BOM; ZWJ and VS16 are tolerated in `.md`/`.txt`.

## Not yet verified

- Run on a private test repository (2026-12-12): `secrets`, `unicode`, `trailers`, `protected-tests` and `lint-python`
  pass on a clean install and fail on seeded defects (invisible character, rule 6 violation, unused import, existing
  test edited without a specific owner, fake token). `deps` and `sast` were tried on a public test repository on
  2026-12-17 (a clean change, a vulnerable `requests`, `shell=True` behind `# nosec`); they use no feature of GitHub
  Advanced Security. Not exercised: private index (`index-url`), organisation-level rulesets, fork pull requests.
- `actions/checkout` must be v6.0.3 or later in SHA-256 repositories (v4 fails to fetch the pull request commit).
- `secrets` does not scan branches that have no pull request: rely on GitHub push protection or a scheduled scan
  of all refs for those.
- `secrets` has known blind spots: content added only while resolving a merge commit is not read, and a pull
  request can silence findings with `.gitattributes` (`-diff`), `.gitleaks.toml`, `.gitleaksignore` or a
  `gitleaks:allow` comment. The CODEOWNERS template protects the two gitleaks files; review the rest.
- The ruleset requires one approval for every change: the second reviewer of C3 (sensitive) is not enforced.
  `doctor` warns while no ruleset asks for it (it reads GitHub from `origin`, or `--repo`).
- Third-party actions are pinned to a commit, the gitleaks image in `secrets` and the OSV-Scanner image in `deps` to a digest, and Bandit to an exact version. The actions run on Node 24, which needs a
  runner 2.327.1 or later on self-hosted runners. Nothing raises those pins by itself: review and update them here. In a repository, upgrade the command, run `update` (with
  `--sha <new commit>` if it was installed with `--pinned-actions`, or it keeps calling the old actions, and `doctor`
  does not report it), then `github-setup --apply` if the ruleset changed.
- The required status check name in `rulesets/default-branch.json` (`guardrails`) must match the job name. It is
  accepted from GitHub Actions only (`integration_id` 15368, its app on github.com; check the id on GitHub Enterprise
  Server). The ruleset was applied to the test repositories (merge blocked without a second approver, `guardrails`
  accepted as required check; the `integration_id` was stored, rejection of another source was not tried); see the
  import limit above.
- `deps` and `sast` need no GitHub Advanced Security (ADR 0014). `deps` needs the network: OSV-Scanner asks
  api.osv.dev about each package, so a closed network needs a mirror of it. A finding is accepted only in
  `.factory/scan-exceptions.json`, with a reason, an owner and an expiry date (the file's format is proposed, not yet
  approved); `# nosec` is ignored. `deps` fails when a lock file cannot be read and passes, with a note, when there is
  none. `sast` reads Python only. Where GHAS is available, dependency review and CodeQL can replace them in their
  `action.yml`, as any tool can (the table above).
