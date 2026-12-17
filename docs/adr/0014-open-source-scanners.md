# 0014. Open-source scanners for dependencies and code

Status: accepted (2026-12-17), except the exceptions file (3), which is proposed. The maintainers left the tools and
the thresholds to this record and asked for a proposal for the exceptions file. Nothing is built yet: the check of the results, then the two steps, come in the
next pull requests. It settles point 4 that [ADR 0011](0011-target-architecture.md) leaves open.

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
  wanted: the team then fixes it or records an exception, which unblocks merging. A repository with no lock file or
  manifest OSV-Scanner reads passes, and the log says nothing was scanned; a lock file it cannot parse, or any other
  error of the tool, fails.
- `sast`: a finding of medium or high severity, reported with medium or high confidence, fails. Low ones are listed
  and do not fail. The scope follows `lint-python`: the Python files changed by the pull request on an existing
  repository, every file on one created with `--scaffold`, so old code does not block every pull request. Bandit's
  inline `# nosec` is ignored: a finding is accepted in the exceptions file, where a code owner sees it, not in a
  comment anyone can add.

**3. The exceptions file.** Proposed and built as follows; the maintainers can change it before the build is merged.

- `.factory/scan-exceptions.json` in the repository. Under `/.factory/`, so a pull request that changes it is C3
  (sensitive, [ADR 0012](0012-policy-source.md)) and needs its code owner.
- Read from the pull request itself, not from its base: an exception is added in the pull request that needs it, and
  the reviewer sees it next to the finding it accepts.
- Format:

  ```json
  {
    "version": 1,
    "exceptions": [
      {"scanner": "deps", "id": "GHSA-x84v-xcm2-53pg", "reason": "not reachable: we never follow redirects",
       "owner": "@alice", "expires": "2027-03-31"},
      {"scanner": "sast", "id": "B602", "path": "tools/release.py", "reason": "fixed command, no user input",
       "owner": "@alice", "expires": "2027-06-30"}
    ]
  }
  ```

- Each entry needs `scanner`, `id`, `reason`, `owner` and `expires`. For `deps`, `id` may be any of the advisory's
  names (OSV, GHSA, CVE, PYSEC). For `sast`, `id` is Bandit's test id and `path` is required: one file, from the root
  of the repository, written with `/` and no pattern, compared with the file Bandit names. It covers every finding
  of that rule in that file, not one line; it never covers a rule for the whole repository.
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
  database, is not set up. In a closed network, point it at a mirror or use the organisation's tool.
- `deps` only sees what a lock file or manifest declares. A package installed by a script, or vendored, is not seen.
- `sast` only reads Python. Another language needs its own tool.
- Bandit's rules are patterns. It misses what it has no rule for, and its findings need reading.
- The thresholds and the one-year limit are the factory's; a repository cannot raise or lower them.
- The exceptions file is trusted as reviewed: the check reads what the pull request contains. Its protection is the
  code owner of `/.factory/` and the C3 class, not the check.

## Open for the maintainers

Raised by the architecture review of the build; the record does not settle them.

1. **Who may accept a finding.** The exceptions file is read from the pull request, while the policy of
   [ADR 0012](0012-policy-source.md) is read from the base. So one pull request can add a vulnerability and the entry
   that accepts it, with one approval, while the second C3 reviewer is not required (point 3 of ADR 0011). Read it from
   the base, which means an entry helps only the next pull request, or keep the head and wait for the second reviewer?
2. **How wide an entry is.** A `deps` entry names an advisory and covers it in every package and lock file, later ones
   included. Add a package or a lock file to it, as `sast` entries name a file?
3. **Who the owner is.** `owner` is free text that nothing checks. Check it against `CODEOWNERS`, or call it
   information only?
4. **Adoption.** Every vulnerability fails, so installing the factory, or a new advisory against an existing package,
   turns every open pull request red. A period where the scans only report, or is the exceptions file enough?
5. **The factory's own files.** With `scope: all`, Bandit also reads the checks the factory copies into
   `.github/scripts/` and its hook; today it lists only low findings there. Leave them out of the scan?
6. **Pins and their tools.** Who moves the OSV-Scanner digest and the Bandit version, and how often; Bandit's own
   dependencies are not pinned. And should the thresholds move to `scripts/policy.json` with the other shared rules?
7. **Closed networks.** `deps` needs `api.osv.dev` and the image registry. Offline mode, with a downloaded database, as
   the default for some organisations?

## Rejected for now

- **pip-audit** for dependencies: Python only, when the dependency scan should not depend on the profile.
- **Semgrep or its fork Opengrep** for code: several languages, but its useful rules come from a registry with its own
  licence and need the network. To reconsider for the cryptography rules of [ADR 0009](0009-cryptography-inventory.md)
  step 3, which need custom rules.
- **Failing only on what the pull request adds**: OSV-Scanner has no such mode, and a vulnerability already in the
  repository is still there.
- **A severity threshold for dependencies**: see 2.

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
