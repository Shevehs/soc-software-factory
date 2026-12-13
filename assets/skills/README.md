# assets/skills

Skills follow the open `SKILL.md` format (folder with `SKILL.md`, a `name` matching the folder, a one-line `description`).
The installer copies every skill folder except `factory-setup` (only its `SKILL.md`), each of which the
[registry](../STATUS.md) must list (`python3 scripts/registry.py`), into the skill folder of the chosen agent (`.claude/skills/`, `.agents/skills/` for Codex,
`.github/skills/`; none for Genie Code); `factory.py setup` does the same for `factory-setup` in a clone of this repository.

| Skill | Used where | Purpose |
| --- | --- | --- |
| `factory-setup` | in a clone of this repository (`factory.py setup --harness X` writes it for your agent) | install and check the guardrails in another repository |
| `factory` | installed in every target repository | check or update the setup (`doctor`, `verify`, `update`) |
| `plan-change` | installed in every target repository | change class, plan and C3 test cases, then wait for a yes ([trial](plan-change/TRIAL.md)) |

Planned minimal library: `check-dependency` ([ADR 0006](../../docs/adr/0006-conventions-and-first-assets.md)). Not written yet.
