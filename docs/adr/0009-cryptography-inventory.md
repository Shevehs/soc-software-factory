# ADR 0009: An inventory of the cryptography a repository uses

Status: proposed. The inventory skill comes with this record; the rule and the CI check below are not built.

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

- Whether step 2 applies without a named reference.
- Which static analysis rules step 3 uses, and in which languages.
