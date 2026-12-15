# 0005. One command to bring a repository up to date

Status: accepted (2026-12-12). Built so far: the report of the next step; `sync` changes nothing yet.

## Context

Bringing an installed repository up to date takes three commands, in this order:

1. `soc-factory upgrade` changes the command on the workstation;
2. `soc-factory update --target <path>` changes files in the repository, which then go through a pull request;
3. `soc-factory github-setup --repo OWNER/NAME --apply` changes the ruleset on GitHub.

`upgrade` names the next step, and `doctor` names the fix for what it can see. No command covers the three
steps in order, and `doctor` does not say that the command is behind the factory, that files other than the checks are
outdated, or that the pinned commit of a `--pinned-actions` install is old.

## Decision

Add `soc-factory sync`, run in a target repository. It reads the current state, does the next step, and says what is
left. The user runs the same command until it says there is nothing to do.

| State found | What `sync` does |
|---|---|
| The factory's default branch is ahead of the installed command | shows both commits; after a yes, upgrades, then carries on with the new command |
| `update` would create or change a file on the default branch | shows the changes; after a yes, writes them on a branch and opens a pull request |
| That pull request is open | says to merge it, then to run `sync` again |
| Files are merged, the ruleset lacks a wanted setting | shows the ruleset before and after; after a yes, applies it |
| Nothing differs | says so, with what it could not check |

### `doctor` and `sync`

`doctor` says what is wrong and never changes anything; `sync` acts, one confirmed step at a time. `doctor` compares with
the installed command and uses the network only for GitHub (with `--repo`, or from a github.com `origin`
unless `--offline`), so after a change in the factory it can report a
repository as fine while an older command is installed. It also reports what no update can fix, such as `TODO` sections,
missing owners or the missing hook. It stays the check that a person, CI or an agent can run at any time.

### How the state is read

- **Files are read from the default branch of the remote, freshly fetched**, never from the working copy or a local
  branch. So the ruleset step cannot be reached by standing on the update branch.
- **The update pull request is found by its branch name**, fixed for this purpose. `sync` creates that branch from the
  freshly fetched default branch, and only with a clean working tree. A branch already merged is recreated; one that is
  closed or holds unmerged work stops the run, and is never deleted.
- **The workflow and the copied checks are judged as `doctor` judges them.** An edited check, or a deleted installed
  file, is never "nothing differs": `sync` stops and says what to do.
- **Another file the user edited, which `update` keeps, is not a difference.** An unresolved `.factory-new` is one.
- **The ruleset step exists only at the standard level with CI.** With `--no-ci`, no `guardrails` check would ever be
  reported, and requiring it would block every merge; the starter level needs no ruleset. `sync` says it skipped it.

### Rules

- **One yes per change.** Each of the three changes is shown and confirmed on its own. Without a terminal, `sync`
  changes nothing: it reports the next step and the command that does it. A terminal is a guard rail, not proof that a
  person is answering; the skill never answers for the user.
- **Never backwards.** It upgrades only to a commit that descends from the installed one, as read from the factory's
  repository. It writes no file and no ruleset when the lock records a commit the command does not descend from, when
  that cannot be established, or when the user declines an upgrade; it then gives the manual commands.
- **Never weakens or erases.** What the repository added to the ruleset (rules, required checks, stricter values) is
  kept; `sync` only adds or tightens what the factory wants.
- **The order is fixed**: command, files, ruleset.
- **Never merges or approves.**
- **Where the command cannot upgrade itself** (installed from a wheel or a folder, or run from a clone), that step is
  skipped and reported as not checked. The rule above still applies.
- **Pinned installs.** It passes the command's commit to `update`, after checking that the command comes from the
  repository the workflow calls; otherwise it stops.
- **Conflicts.** `sync` writes the files on its branch and commits nothing. The user merges each `.factory-new`,
  records it with `update --keep`, commits, and opens the pull request from that branch, so the next `sync` finds it.
- **Stops rather than guesses.** Missing rights on the ruleset end the run with what to ask for. A ruleset GitHub does
  not offer (private repository of a free account) is reported as not protected, never as up to date.
- The commit it writes needs `--assisted`, as `init --commit` does.

The three commands stay, for scripts and troubleshooting.

## Relation to earlier decisions

- [ADR 0001](0001-dependencies-and-package-index.md) lists the commands that may use the network, only when asked. This
  adds `sync` to that list, including its report without a terminal. `update` and `verify` stay offline.
- [ADR 0002](0002-install-as-a-cli.md) describes upgrading as two steps. This adds one command over them and keeps its
  rule that nothing updates a repository by itself.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Document the three steps better | The order and the `--sha` case still rest on memory |
| One command that does everything at once | The pull request must be reviewed between the files and the ruleset |
| `doctor --fix` instead of a new command | The check that is safe to run anywhere would become one that can change GitHub |
| Let `update` apply the ruleset | A file command would change live GitHub settings, without review and with admin rights |
| Organisation-level reusable workflow and ruleset | Removes the per-repository update, but needs an organisation and plan; to revisit |

## Consequences

- One command to learn; the `/soc-factory` skill can call it to learn the next step, and leaves the confirmations to
  the user.
- The command has to replace itself and continue with the new version; this needs its own tests.
- "Behind" is measured from the factory's default branch, so any merge there offers an upgrade. With releases, it
  should follow the latest release instead.
- Other repositories that install the factory are still updated one at a time.
