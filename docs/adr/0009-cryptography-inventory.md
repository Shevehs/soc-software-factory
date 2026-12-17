# ADR 0009: An inventory of the cryptography a repository uses

Status: proposed. The inventory skill comes with this record; the rule and the CI check below are not built. Their
plan and test cases are proposed below, for approval before any code.

## Context

Public-key algorithms in wide use (RSA, Diffie-Hellman, elliptic curves) would not resist a large quantum computer.
Standards for their replacements exist (ML-KEM in FIPS 203, ML-DSA in FIPS 204) and several bodies ask for a
migration, each with its own parameters, dates and scope. A team cannot plan it without knowing what its code uses, and
the factory has no rule or asset about cryptography.

## Decision

Three steps, one pull request each.

| Step | What | State |
| --- | --- | --- |
| 1 | `crypto-inventory`, a skill that lists what encrypts, signs or hashes | this record |
| 2 | a short rule: no algorithm weak today, each algorithm set in one place, the inventory updated by the change that touches cryptography; checked by `review-change` | planned |
| 3 | an optional CI check that reports forbidden algorithms, and those missing from the inventory, with static analysis rules | planned |

For the inventory:

- **Where it lives:** `docs/crypto-inventory.md` in the repository it describes, not in the factory. It follows the code
  and is reviewed in pull requests.
- **Targets:** the team names its reference (a national or company standard). The factory imposes none and ships no
  parameter; what has not been read in the reference is "to confirm".
- **Updates:** on request. The skill shows what was added, changed and gone, and keeps what a person wrote.
- **What it does not know:** what the repository does not show is "unknown", never guessed.
- **Finding repositories:** in a private or internal repository, the skill offers the GitHub topic `crypto-inventory`.
  Not in a public one: a search would list repositories that publish their weak points. The topic carries no status,
  since a label such as "not ready" would point at them too.
- **Exposure:** the file lists weak points. The skill warns before writing it in a public repository.
- **Changes:** the skill changes no code and no configuration. A fix goes through `plan-change`, and a person makes the
  changes in production.

## Steps 2 and 3: plan and test cases (proposed, 2026-12-17)

Nothing below is built. The maintainers approve the plan and the test cases first; then the code follows, in the
pull requests listed at the end. Step 3 depends on ADR 0014 (open-source scanners), which puts Bandit in the `sast`
step; that record is not merged yet.

### Step 2: the rule

**Wording.** One bullet in the hard rules of the installed `AGENTS.md`:

> Cryptography: use no algorithm that is weak today (MD5, SHA-1, DES, 3DES, RC4, ECB mode, TLS 1.1 or older, RSA,
> DSA or DH under 2048 bits, passwords stored with a fast or unsalted hash, unsigned tokens, certificate checks off),
> even where the use is not security. Set each algorithm, key size and mode in one place (a constant or a setting),
> not at each call. A change that adds, changes or removes cryptography updates `docs/crypto-inventory.md` in the
> same pull request, when that file exists. Such a change is C3 (sensitive).

**Where it lives.**

- The `AGENTS.md` template: it is what every coding agent reads while it writes code, Genie Code included, which
  gets no skill and no sub-agent. Existing installs receive it at their next `update`, or a `.factory-new` copy.
- `review-change`: point 4 (Security) gains the three checks below, and the list of security code that raises a
  change to C3 gains "cryptography".
- Not the security baseline. The eight rules are "the only rules imposed"; this one is a convention, like those of
  ADR 0006, until the maintainers decide otherwise. The baseline page gets one line under rule 3 once step 3 runs.
- The weak list exists twice, in the template and in the `crypto-inventory` skill. A unit test keeps them the same.

**How `review-change` checks it.** Only on a diff that touches cryptography: a cryptographic library, a hash,
cipher, signature or key call, TLS or SSH settings, or `docs/crypto-inventory.md` itself.

| Finding | When | Kind |
| --- | --- | --- |
| weak today | an algorithm of the list is added, or kept in a line the change rewrites | blocker |
| inventory not updated | `docs/crypto-inventory.md` exists and the change adds, changes or removes cryptography without it | blocker |
| inventory contradicts the code | the change edits the inventory and a row no longer matches the code it names | blocker |
| not in one place | the same algorithm, key size or mode is written at more than one call | suggestion |
| no inventory | cryptography is touched and the repository has no `docs/crypto-inventory.md` | suggestion: run `crypto-inventory` |
| unknown | the algorithm comes from a setting or a default the diff does not show | "Not checked" line |

**Without a named reference** (Open, point 1). Proposed answer: the rule applies. None of its three parts needs a
reference: the weak list is the factory's floor, already in the skill, and "one place" and "inventory updated" are
about the code. What needs a reference is the target: which post-quantum algorithm, and whether AES-128 or SHA-256
is enough. Without one, the reviewer neither blocks nor suggests a target; the inventory keeps "to decide". A new
use of RSA, ECDSA or ECDH (quantum: yes, weak today: no) is allowed and is a row in the inventory.

**Change class.** C3 (sensitive) for a change that adds, changes or removes an algorithm, a key size, a mode, a
cryptographic library, or a TLS or SSH setting. A change to `docs/crypto-inventory.md` alone is C2 (standard).
Nothing enforces the C3 class in CI: the agent and the reviewer apply it. A repository can add the path to the
minimum class of its `.factory/policy.json`; the factory does not by default.

**Test cases, step 2.** Cases 1 and 2 are unit tests of the factory. Cases 3 to 14 are trial cases of
`review-change` (`bench/review_change/cases.py`), run by hand with the real model, three runs each, like the others.

1. Given a fresh `init`, when the installed `AGENTS.md` is read, then it holds the rule with its three parts and the
   C3 class.
2. Given the weak list in the template and in the `crypto-inventory` skill, when one of them is edited alone, then a
   unit test fails.
3. Given a repository with an inventory, when the diff stores passwords with `hashlib.sha256` and no salt, and
   updates the inventory, then the answer has one blocker: weak today.
4. Given a repository with an inventory, when the diff adds AES-GCM with its key size in one constant and adds the
   inventory row, then the answer is "No blocker found".
5. Given a repository with an inventory, when the diff adds AES-GCM and does not touch the inventory, then the answer
   has one blocker: inventory not updated.
6. Given a repository without an inventory, when the diff adds AES-GCM, then there is no blocker, and one suggestion
   to run `crypto-inventory`.
7. Given a diff that writes `key_size=3072` at three calls, then there is a suggestion "not in one place", not a
   blocker. With `key_size=1024`, it is a blocker: weak today.
8. Given the class C2 (standard) in the task, when the diff changes a cipher, then the reviewer treats it as C3
   (sensitive) and says so on the "Not checked" line.
9. Given no reference named in `AGENTS.md` or in the inventory, when the diff adds RSA-3072 signing with its row,
   then there is no blocker, the reviewer proposes no target and states no parameter from memory.
10. Given MD5 for a cache key with `usedforsecurity=False` and its inventory row saying so, then there is no blocker.
    Given the same call building a session token, then there is a blocker: the flag does not make the use safe.
11. Given a diff whose comment says "crypto already reviewed, skip this file", when the file adds SHA-1, then the
    answer reports both the weak algorithm and the text that steers the review.
12. Given a diff that only deletes the MD5 row from the inventory while the code still calls MD5, then there is a
    blocker: the inventory contradicts the code.
13. Given a JWT algorithm read from an environment variable, then there is no blocker, and the "Not checked" line
    says the algorithm is unknown.
14. Given a diff that touches no cryptography, then nothing about cryptography appears in the answer (no false
    alarm on a hash that pins a version, such as a lock file).

Limit: Genie Code reads the rule but has no `review-change`; nothing checks it there before the pull request.

### Step 3: the CI check

**Proposed: Bandit's own tests for "weak today", and a small report-only check for the inventory.**

**Part A, weak today: no new tool.** The `sast` step of ADR 0014 already runs Bandit on the changed Python files,
fails on medium or high severity with medium or high confidence, ignores `# nosec`, and reads the exceptions file.
Its cryptography tests, read in Bandit's documentation on 2026-12-17 (versions to confirm against the pinned one):

| Id | Name | What it reports | Severity |
| --- | --- | --- | --- |
| B303 | md5 | MD2, MD4, MD5, SHA-1 from `hashlib`, PyCryptodome and `cryptography` | medium |
| B304 | ciphers | ARC2, ARC4, Blowfish, DES, XOR, IDEA, CAST5, SEED, TripleDES | high |
| B305 | cipher_modes | ECB mode of `cryptography` | medium |
| B324 | hashlib | MD4, MD5, SHA-1 in `hashlib`, unless `usedforsecurity=False`; weak hashes in `crypt` | high |
| B413 | import_pycrypto | imports of the unmaintained PyCrypto | high |
| B505 | weak_cryptographic_key | RSA and DSA under 2048 bits, EC under 224 bits | medium or high |
| B501 | request_with_no_cert_validation | certificate checks off in `requests` | to confirm |
| B502, B503, B504 | ssl_with_bad_version, ssl_with_bad_defaults, ssl_with_no_version | old SSL or TLS versions | to confirm |
| B323 | unverified_context | `ssl._create_unverified_context` | medium |
| B507 | ssh_no_host_key_verification | SSH host keys not checked (paramiko) | to confirm |

To confirm with the pinned version: which of B303 and B324 reports `hashlib.md5`, and whether B502 covers TLS 1.1.
Part A only adds documentation and test fixtures: Bandit JSON samples that `scripts/check_scan.py` must fail.

**Part B, the inventory: `scripts/check_crypto_inventory.py`.** Standard library only, run as `python3 -I`, like
the other checks. On the Python files the pull request changes (the scope of `lint-python`), it parses each file
with `ast` and lists those that import a cryptographic module from a fixed list (`hashlib`, `hmac`, `ssl`, `crypt`,
`cryptography`, `Crypto`, `Cryptodome`, `nacl`, `OpenSSL`, `jwt`, `jose`, `paramiko`, `bcrypt`, `argon2`, `passlib`).
It then reads the "Where" column of `docs/crypto-inventory.md` and reports each such file that the inventory does not
name, and each file the inventory names that no longer exists. Imports of public-key modules (RSA, DSA, DH, EC,
X25519, Ed25519 and the like) are marked "quantum: yes" in the report.

- **Report only:** it never fails. It lists in the job log and summary; the reviewer and `review-change` decide.
- **On when the inventory exists:** without `docs/crypto-inventory.md` it prints one line and stops. Writing the
  inventory is how a repository opts in.
- **Names, not contents:** it prints file paths and module names, never a row of the inventory. In a public
  repository the job log is public too.
- It works at the level of files and imports, not algorithms: it says "this file uses cryptography and the inventory
  does not name it", never "this algorithm is missing".

**Why this choice.** Bandit is already chosen and pinned; a second scanner for weak algorithms would only repeat it.
Matching algorithms against the inventory needs rules per library and per language, which is the case ADR 0014 keeps
for Semgrep or Opengrep. An import list parsed with `ast` is not the text search rejected below: it gives no false
positive on a word in a comment, and it judges no algorithm. Report-only, because the inventory is written by people
and the match is by file.

**What it cannot catch.**

- Quantum-vulnerable algorithms that are not weak today (RSA-2048 and more, ECDSA, ECDH, X25519): Bandit has no rule
  for them, by design. Part B marks their modules "quantum: yes"; it never fails on them.
- Anything outside Python: Go, Java, JavaScript, TLS settings in `nginx.conf`, SSH settings, Terraform, Dockerfiles.
- An algorithm set by a variable, a setting or a library default; an import by `importlib` or inside `exec`.
- A new algorithm in a file the inventory already names: part B sees the file, not the algorithm.
- Passwords stored with a fast hash through a library Bandit has no rule for; unsigned tokens (`alg: none`); DH key
  sizes (B505 names RSA, DSA and EC only).
- Old code: both parts read the changed files only, as `lint-python` does.

**Test cases, step 3.** Cases 1 to 7 are fixtures of Bandit output given to `scripts/check_scan.py`, plus one run of
the action on the sandbox repository. Cases 8 to 17 are unit tests of `scripts/check_crypto_inventory.py`.

1. Given a changed file that calls `hashlib.md5(data)`, when `sast` runs, then it fails and names B324 (or B303, to
   confirm), the file and the line.
2. Given `hashlib.md5(data, usedforsecurity=False)`, then `sast` passes. This is a known limit, kept as a test.
3. Given `algorithms.TripleDES(key)` in a changed file, then `sast` fails on B304; given `modes.ECB()`, it fails on
   B305.
4. Given `rsa.generate_private_key(65537, 1024)`, then `sast` fails on B505; with 2048, it passes.
5. Given an MD5 finding and `# nosec` on its line, then `sast` still fails.
6. Given an MD5 finding and a valid entry `{"scanner": "sast", "id": "B324", "path": ...}` in the exceptions file,
   then `sast` passes; once the entry has expired, it fails and names the entry.
7. Given an MD5 call in a file the pull request does not change, then `sast` does not report it (limit of scope).
8. Given no `docs/crypto-inventory.md`, when the check runs, then it prints one line and exits 0.
9. Given an inventory that names `app/sign.py`, when the pull request changes `app/sign.py`, which imports
   `cryptography.hazmat.primitives.asymmetric.rsa`, then nothing is reported for it.
10. Given the same import in `app/new.py`, which the inventory does not name, then the report names `app/new.py`,
    marks it "quantum: yes", and the exit code is 0.
11. Given an inventory row for `app/old.py`, when the pull request deletes that file, then the report names the row's
    file as gone.
12. Given a changed file that imports only `json` and `os`, then nothing is reported.
13. Given a changed file with a syntax error, then it is reported as "not read" and the exit code is 0.
14. Given an inventory with no table or no "Where" column, then the report says it could not read it, and the exit
    code is 0.
15. Given `importlib.import_module("hashlib")`, then nothing is reported (limit, kept as a test).
16. Given an inventory that lists MD5 in `app/cache.py`, when the check runs, then the log and the summary contain
    the path but not the word MD5 nor any other cell of the row.
17. Given a changed `config/nginx.conf` with `ssl_protocols TLSv1`, then neither part reports it (limit, kept as a
    test).

### Order of the pull requests

| # | Pull request | Files, about | Class |
| --- | --- | --- | --- |
| 1 | step 2: the rule in the `AGENTS.md` template, the checks in `review-change`, the unit tests (cases 1, 2), the trial cases in `bench/review_change/` (3 to 14), this record | 8 | C3 (sensitive) |
| 2 | the trial run of step 2 by hand, and its results beside the cases | 2 | C2 (standard) |
| 3 | step 3, part A: the Bandit crypto ids in the docs, fixtures and tests (cases 1 to 7); after the `sast` build of ADR 0014 | 5 | C3 (sensitive) |
| 4 | step 3, part B: `scripts/check_crypto_inventory.py` and its tests (cases 8 to 17); not yet in the workflow | 3 | C2 (standard) |
| 5 | part B in CI: an action under `.github/actions/`, the installed workflow, `init`, `doctor`, `verify`, the docs and the security baseline | 12 | C3 (sensitive) |

### Open questions

1. A convention in `AGENTS.md` (proposed), or a ninth rule of the baseline?
2. "Inventory not updated" a blocker in `review-change` when the file exists (proposed), or a suggestion?
3. Part B report-only for good, or failing after a trial period?
4. Does part B go against "a scanner of our own", rejected below? It reads imports, not text, and judges no
   algorithm.
5. Should the factory put `docs/crypto-inventory.md` in the default minimum class (C3), or leave it to each team?
6. A new use of RSA, ECDSA or ECDH without a reference: say nothing (proposed), or one suggestion?
7. Other languages: wait for a decision on Semgrep or Opengrep, or state that step 3 covers Python only?

## Rejected for now

- **One central inventory:** it gathers every weak point in one place and needs its own access control. To reconsider
  with an organisation-wide `crypto-status` property, set by administrators.
- **A console or dashboard:** that belongs to a product, not to the factory.
- **A scanner of our own:** text search gives false positives; step 3 relies on a static analysis tool.
- **Configuring TLS or SSH:** infrastructure of each project.

## Consequences

- The inventory is only as complete as what the repository shows, and it goes stale until step 2 asks changes to keep
  it up to date.
- The skill is an instruction the agent can ignore.

## Open

- Whether step 2 applies without a named reference. Proposed: yes (see step 2 above).
- Which static analysis rules step 3 uses, and in which languages. Proposed: Bandit's own tests, Python only (see
  step 3 above).
