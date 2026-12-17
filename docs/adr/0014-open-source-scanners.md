# 0014. Open-source scanners for dependencies and code

Status: accepted (2026-12-17). The maintainers left the tools and the thresholds to this record and answered its
questions on the exceptions file on 2026-12-17; four points stay open as proposals (below).

Nothing is built yet. The next pull requests build the first version of the exceptions file: read from the pull request
itself, no package or lock file in a `deps` entry, no owner check. Reading it from the base and checking the owner come
in later pull requests. It settles point 4 that [ADR 0011](0011-target-architecture.md) leaves open.

## Context

Rule 3 of the [security baseline](../security-baseline.md) asks for a dependency scan and a code scan on every pull
request. The installed workflow ships both commented out: `deps` runs GitHub's dependency review and `sast` runs
CodeQL, and on a private repository both need GitHub Advanced Security (GHAS). Without it the step turns the whole
`guardrails` check red, so rule 3 is not covered by default and `doctor` warns.

The tools are placeholders: the organisation will choose its own. So the choice here is one tool for each, the
simplest that runs without GHAS, keeps the factory's rules (no telemetry, pinned versions, a configurable package
index, [ADR 0001](0001-dependencies-and-package-index.md)), and is easy to replace.

## Decision

**1. One tool for each, on by default.**

| Step | Tool | How it runs | Why this one |
| --- | --- | --- | --- |
| `deps` | [OSV-Scanner](https://github.com/google/osv-scanner) v2 | its image, pinned to a digest, as `secrets` runs gitleaks, but with the network (below) | every ecosystem it finds a lock file for, not only Python; a free advisory database (OSV) that includes GitHub's |
| `sast` | [Bandit](https://github.com/PyCQA/bandit) | from the package index, an exact version, as `lint-python` installs ruff | Python is the only profile; ships its own rules, so no rule registry to reach |

Both steps are switched on in the installed workflow at the standard level, as the other checks are; the starter level
still runs neither. Dependency review and CodeQL stay documented as the replacement where GHAS is available.

**2. What fails.** The thresholds are set in the factory and are the same in every repository.

- `deps`: every known vulnerability fails, whatever its severity. OSV gives no score for many advisories, and a
  threshold would let those pass without anyone deciding it. The scan covers the whole repository, not only what the
  pull request changes: a new advisory against a dependency already there turns the next pull request red. That is
  wanted: the team then fixes it or records an exception, which unblocks merging. There is no period where the scans
  only report, at install or later (decided 2026-12-17): for a security team a red pull request is the right state, and
  the exceptions file is how a finding is accepted. A repository with no lock file or manifest OSV-Scanner reads passes,
  and the log says nothing was scanned; a lock file it cannot parse, or any other error of the tool, fails.
- `sast`: a finding of medium or high severity, reported with medium or high confidence, fails. Low ones are listed and
  do not fail. The scope follows `lint-python`: the Python files changed by the pull request on an existing repository,
  every file on one created with `--scaffold`, so old code does not block every pull request. The checks the factory
  copies into `.github/scripts/` and its hook are scanned like the rest (decided 2026-12-17): a finding there is fixed
  in the factory or excepted. Bandit's inline `# nosec` is ignored: a finding is accepted in the exceptions file, where
  a code owner sees it, not in a comment anyone can add.

**3. The exceptions file.** Decided on 2026-12-17, except what open points 1 to 3 propose.

- `.factory/scan-exceptions.json` in the repository. Under `/.factory/`, so a pull request that changes it is C3
  (sensitive, [ADR 0012](0012-policy-source.md)) and needs its code owner.
- Read from the base of the pull request, as the policy of ADR 0012 is: an exception counts once it is merged, so one
  pull request cannot add a finding and accept it with one approval. How an exception is then added at all is open
  point 1.
- Format (`package` and `lockfile` are proposed, open point 2):

  ```json
  {
    "version": 1,
    "exceptions": [
      {"scanner": "deps", "id": "GHSA-x84v-xcm2-53pg", "package": "requests", "lockfile": "tools/uv.lock",
       "reason": "not reachable: we never follow redirects", "owner": "@alice", "expires": "2027-03-31"},
      {"scanner": "sast", "id": "B602", "path": "tools/release.py", "reason": "fixed command, no user input",
       "owner": "@alice", "expires": "2027-06-30"}
    ]
  }
  ```

- Each entry needs `scanner`, `id`, `reason`, `owner` and `expires`. For `deps`, `id` may be any of the advisory's names
  (OSV, GHSA, CVE, PYSEC), and, as proposed in open point 2, `package` and `lockfile` are required: the entry covers
  that advisory in that package in that lock file only, never a lock file added later. For `sast`, `id` is Bandit's test
  id and `path` is required. Both paths name one file, from the root of the repository, written with `/` and no pattern.
  A `sast` entry covers every finding of that rule in that file, not one line; it never covers a rule for the whole
  repository.
- `owner` must be listed in `CODEOWNERS`, as read from the base; otherwise the check fails. Which line of it counts
  is open point 3.
- `expires` is a date, `YYYY-MM-DD`, compared with the day the check runs (UTC on GitHub's runners): the entry applies
  up to and including that day, and is refused if it is more than 366 days ahead. Once past, the entry no longer
  applies and the check names it, so an accepted risk is looked at again. A pull request that passed can therefore
  fail on a later run: that is the point of the date.
- An entry that matches nothing is reported, without failing.
- A file that cannot be read, or an entry that misses a field, fails the check: never a silent pass.

**4. Results.** In the job log, and as a table in the job summary (`$GITHUB_STEP_SUMMARY`), which GitHub shows on the
run's page. Nothing is uploaded: there is no code scanning without GHAS.

**5. One check script.** `scripts/check_scan.py` reads the JSON output of either tool, applies the threshold and the
exceptions, prints the results and sets the exit code. It follows the rules of the other checks: standard library
only, run as `python3 -I`, copied with the others by the default install. Replacing a tool means a new action and, if
its output differs, a reader in that script.

## What it does not do

- `deps` needs the network: OSV-Scanner asks `api.osv.dev` about each package. Its offline mode, with a downloaded
  database, is to be offered as an option an organisation can make its default (decided 2026-12-17, not built); where
  the database comes from is settled with the organisation.
- `deps` only sees what a lock file or manifest declares. A package installed by a script, or vendored, is not seen.
- `sast` only reads Python. Another language needs its own tool.
- Bandit's rules are patterns. It misses what it has no rule for, and its findings need reading.
- The thresholds and the one-year limit are the factory's; a repository cannot raise or lower them.
- An entry is trusted as reviewed once it is in the base: its protection is the code owner of `/.factory/` and the C3
  class, not the check. The check finds the owner's name in `CODEOWNERS`; it cannot tell
  whether that person approved.

## Open for the maintainers

Proposals, not decided.

1. **How an exception is added.** Read from the base, the pull request that adds an exception would itself fail on the
   finding it accepts, since the base does not have the entry yet. Proposed: a pull request that changes nothing but
   the exceptions file is read from its own head. It is C3 and needs its code owner; the reviewer reads only the
   acceptance, and the log shows the finding. A change that brings a known vulnerability then takes two pull requests:
   the exception, then the change. Without this rule, only an administrator's bypass would merge an exception.
2. **How wide a `deps` entry is.** Proposed: it names the package and the lock file, as a `sast` entry names a file,
   so an acceptance covers only what was reviewed. The cost is one entry per lock file when an advisory appears in
   several. The other way, the advisory alone, also covers lock files added later, which nobody reviewed.
3. **Which owner counts.** Proposed: the owner must own, in `CODEOWNERS`, the file the entry names (the lock file, or
   the Python file of a `sast` entry). Without a lock file in a `deps` entry (if point 2 is declined), the owner of
   `/.factory/` instead. A team (`@org/team`) counts as written: the check cannot see who is in it.
4. **Pins and their tools.** Proposed: the factory's maintainers move the OSV-Scanner digest and the Bandit version in
   a factory release, reviewed like the other pins; Bandit's own dependencies are pinned with their hashes (a
   requirements file installed with `--require-hashes`); the thresholds move to `scripts/policy.json` when it holds
   other shared rules of the checks. How often the pins are checked is not proposed: no figure has been measured.

## Rejected for now

- **pip-audit** for dependencies: Python only, when the dependency scan should not depend on the profile.
- **Semgrep or its fork Opengrep** for code: several languages, but its useful rules come from a registry with its own
  licence and need the network. To reconsider for the cryptography rules of [ADR 0009](0009-cryptography-inventory.md)
  step 3, which need custom rules.
- **Failing only on what the pull request adds**: OSV-Scanner has no such mode, and a vulnerability already in the
  repository is still there.
- **A severity threshold for dependencies**: see 2.
- **A period where the scans only report**, at install or later: declined by the maintainers on 2026-12-17 (see 2).

## Consequences

- Rule 3 is covered by default without GHAS, for Python code and for every ecosystem OSV-Scanner reads.
- Installing the factory on a repository with known vulnerable dependencies turns `guardrails` red until they are
  fixed or excepted. `init` should say so; it does not yet.
- Two more pins to keep current (the image digest, the Bandit version), reviewed like the others.
- `doctor` stops warning that the scans are off, and warns if a repository switches one off.
- The workflow no longer needs the permissions of CodeQL and dependency review (`security-events: write`,
  `actions: read`, `pull-requests: read`): the build removes them.
- The build pull requests update what still calls the scans optional: point 4 of ADR 0011, the
  [security baseline](../security-baseline.md), `guardrails/github/README.md` and the usage guide.
