# assets/skills

Skills follow the open `SKILL.md` format (folder with `SKILL.md`, a `name` matching the folder, a one-line `description`).
The installer copies them to each agent's skill folder: `.claude/skills/`, `.agents/skills/` (Codex), `.github/skills/` (Copilot).

| Skill | Used where | Purpose |
| --- | --- | --- |
| `factory-setup` | in a clone of this repository (`factory.py setup --harness X` writes it for your agent) | install and check the guardrails in another repository |
| `factory` | installed in every target repository | check or update the setup (`doctor`, `verify`, `update`) |

Planned minimal library: `classer-changement`, `rediger-spec`, `verifier-dependance`. Not written yet.
