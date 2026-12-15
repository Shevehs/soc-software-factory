# harnesses/genie-code

Databricks Genie Code, for code kept in a [Git folder](https://docs.databricks.com/aws/en/repos/) connected to GitHub.

```bash
soc-factory init --harness genie-code --codeowner @you
```

Run `soc-factory` from a workstation, on a clone of the repository. Genie Code
[reads `AGENTS.md`](https://docs.databricks.com/aws/en/genie-code/instructions) from the workspace, so the adapter is
that file alone. It also reads `CLAUDE.md`: if the repository has one, give it the same code owner as `AGENTS.md`.
No `soc-factory`, `specify-change`, `plan-change`, `check-dependency`, `fix-finding` or `crypto-inventory` skill is installed: Genie Code does not load skills from a repository by default.

## What to set in the workspace

The factory does not set or check any of this.

- **Approvals.** Genie Code runs code and queries with your own permissions. Set it to **Ask first**; Databricks calls
  [auto-approve](https://docs.databricks.com/aws/en/genie-code/navigate-genie-code), on by default for new users, a
  productivity feature, not a security boundary.
- **Data.** No production data in the agent's context: use an identity or workspace that cannot read it, or only
  masked or aggregated data (socle rule 1).
- **Commits.** CI and the ruleset are what block, whatever runs in the Git folder. Every commit
  needs its trailers in the last paragraph of the message, for example:

  ```
  Factory-Assisted: genie-code/D2
  Change-Class: C2
  ```

## Skills

Genie Code [loads skills](https://docs.databricks.com/aws/en/genie-code/skills) from the workspace, not from the
repository:

| Way | Where | Who gets it |
| --- | --- | --- |
| Personal | `/Users/<you>/.assistant/skills/<name>/` | you |
| Workspace-wide | `/Workspace/.assistant/skills/<name>/` | everyone; an administrator adds it |
| From a Git folder | Customizations > Skills > New > Add from workspace folder | each person who registers it |

A skill's instructions and scripts run with your permissions: read it first, take it from a fixed commit or release,
and record it in the [registry](../../assets/STATUS.md) (socle rule 7).
[databricks-agent-skills](https://github.com/databricks/databricks-agent-skills) has skills for Databricks, under its
own licence (use with Databricks services only). The factory does not copy or install them.

## Not verified in a workspace

- Whether the factory's pre-commit hook works in a Git folder. Databricks documents
  [pre-commit hooks](https://docs.databricks.com/aws/en/repos/git-operations-with-repos) for Git folders with Git
  CLI access (public preview).
- Whether `AGENTS.md` at the root of the Git folder is read from a notebook in a subfolder.
- Whether the commit box of a Git folder keeps trailers on separate lines.
- Whether an administrator can require **Ask first** for everyone.
- Whether instruction files are cut at 20,000 characters, as documented for Genie Code instructions.
