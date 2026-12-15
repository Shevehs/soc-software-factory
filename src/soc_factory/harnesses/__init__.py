"""The coding agents the factory installs for, and the skills and sub-agents it installs."""

import os

from soc_factory import paths

TOOLS = ("claude-code", "codex", "copilot", "genie-code")
SKILL_DIRS = {"claude-code": ".claude/skills", "codex": ".agents/skills", "copilot": ".github/skills"}
RENAMED = {"factory": "soc-factory"}  # assets that changed name: an opt-out under the old one still holds


def installed_skills():
    """Skills copied into every target repository: each folder of assets/skills with a SKILL.md.

    `skill_files` lists what is installed from each.
    """
    found = (path.parent.name for path in (paths.ROOT / "assets/skills").glob("*/SKILL.md"))
    return sorted(found)


def skill_files(skill):
    """The files of a skill that are installed, relative to its folder: the whole folder (ADR 0013).

    Left out: TRIAL.md, the trial record kept in the factory; hidden files, Python caches and links.
    """
    folder = paths.ROOT / "assets/skills" / skill
    found = []
    for here, dirs, names in os.walk(folder):  # links to folders are not followed
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for name in names:
            path = os.path.join(here, name)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            if name.startswith(".") or name.endswith(".pyc") or os.path.islink(path) or rel == "TRIAL.md":
                continue
            found.append(rel)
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
    """A file of a skill or a sub-agent: the only files `update` removes once they are no longer rendered.

    Any locked file inside a skill's folder counts, never one beside the skills (`.claude/skills/README.md`).
    """
    if rel.startswith(".claude/agents/"):
        return rel.count("/") == 2 and rel.endswith(".md")
    if rel.startswith(".github/agents/"):
        return rel.count("/") == 2 and rel.endswith(".agent.md")
    return any(rel.startswith(d + "/") and "/" in rel[len(d) + 1 :] for d in SKILL_DIRS.values())
