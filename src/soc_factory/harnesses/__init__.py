"""The coding agents the factory installs for, and the skills and sub-agents it installs."""

from soc_factory import paths

TOOLS = ("claude-code", "codex", "copilot", "genie-code")
SKILL_DIRS = {"claude-code": ".claude/skills", "codex": ".agents/skills", "copilot": ".github/skills"}
RENAMED = {"factory": "soc-factory"}  # assets that changed name: an opt-out under the old one still holds


def installed_skills():
    """Skills copied into every target repository: each folder of assets/skills with a SKILL.md."""
    found = (path.parent.name for path in (paths.ROOT / "assets/skills").glob("*/SKILL.md"))
    return sorted(found)


def installed_agents():
    """Sub-agents copied for Claude Code and Copilot: each file of assets/agents but its README."""
    return sorted(
        path.name for path in (paths.ROOT / "assets/agents").glob("*.md") if path.name != "README.md"
    )


def asset_names():
    """What `--without` accepts: the skills and sub-agents the installer ships."""
    return sorted(set(installed_skills()) | {name[: -len(".md")] for name in installed_agents()})


def is_asset(rel):
    """A skill or a sub-agent: the only files `update` removes once they are no longer rendered."""
    if rel.startswith(".claude/agents/"):
        return rel.count("/") == 2 and rel.endswith(".md")
    if rel.startswith(".github/agents/"):
        return rel.count("/") == 2 and rel.endswith(".agent.md")
    return rel.endswith("/SKILL.md") and any(rel.startswith(d + "/") for d in SKILL_DIRS.values())
