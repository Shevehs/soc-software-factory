# assets/skills

Skills follow the open `SKILL.md` format (folder with `SKILL.md`, a `name` matching the folder, a one-line `description`).
The installer copies every skill folder (only its `SKILL.md`) into the skill folder of the chosen agent
(`.claude/skills/`, `.agents/skills/` for Codex, `.github/skills/`; none for Genie Code).

| Skill | Used where | Purpose |
| --- | --- | --- |
| `soc-factory` | installed in every target repository | finish the setup, check and update it (`github-setup`, `doctor`, `update`) |
| `plan-change` | installed in every target repository | change class, plan and C3 test cases, then wait for a yes ([trial](plan-change/TRIAL.md)) |

Planned minimal library: `check-dependency` ([ADR 0006](../../docs/adr/0006-conventions-and-first-assets.md)). Not written yet.
