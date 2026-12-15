# assets/skills

Skills follow the open `SKILL.md` format (folder with `SKILL.md`, a `name` matching the folder, a one-line `description`).
The installer copies every skill folder, each file but `TRIAL.md` (the trial record stays here), into the skill folder
of the chosen agent (`.claude/skills/`, `.agents/skills/` for Codex, `.github/skills/`; none for Genie Code). A file
that leaves a skill, or a skill that is dropped, is removed by `update` unless it was edited ([ADR
0013](../../docs/adr/0013-split-the-installer.md)). A script in a skill follows the rules of the checks: standard library
only, run as `python3 -I`, tested in `tests/`.

**Adding a skill ships it to every target repository.** In the same pull request, add it to the table below and add the
paths of its files to the list in `test_install_claude_code` (`tests/test_factory.py`). The test fails until you do, on
purpose: it keeps a stray or unfinished folder from being shipped unnoticed.

| Skill | Used where | Purpose |
| --- | --- | --- |
| `soc-factory` | installed in every target repository | finish the setup, check and update it (`github-setup`, `doctor`, `update`) |
| `specify-change` | installed in every target repository | for a vague need: questions, requirements with scenarios, then wait for a yes ([trial](specify-change/TRIAL.md)) |
| `check-dependency` | installed in every target repository | before a package is added or upgraded: need, exact name, look-alike, licence, pinned version, then wait for a yes ([trial](check-dependency/TRIAL.md)) |
| `plan-change` | installed in every target repository | change class, plan and C3 test cases, then wait for a yes ([trial](plan-change/TRIAL.md)) |
| `fix-finding` | installed in every target repository | for a scanner or advisory finding: is it real, plan, fix, proof; never silenced ([trial](fix-finding/TRIAL.md)) |
| `crypto-inventory` | installed in every target repository | the cryptography in use, what a quantum computer would break, what is weak today; written after a yes ([trial](crypto-inventory/TRIAL.md)) |

The minimal library of [ADR 0006](../../docs/adr/0006-conventions-and-first-assets.md) is written.
