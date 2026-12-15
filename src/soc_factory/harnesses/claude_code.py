"""Claude Code: its settings and the command guard it runs."""

import json
import re

from soc_factory import paths

CLAUDE_SETTINGS = ".claude/settings.json"
CLAUDE_GUARD = ".claude/hooks/guard.py"


def claude_files(params):
    """The Claude Code settings of the repository and the command guard they register."""
    settings = json.loads(paths.read_source("harnesses/claude-code/settings.json"))
    if params.get("profile") == "python":
        settings["sandbox"]["network"]["allowedDomains"] += ["pypi.org", "files.pythonhosted.org"]
    return {
        CLAUDE_SETTINGS: json.dumps(settings, indent=2) + "\n",
        CLAUDE_GUARD: paths.read_source("guardrails/agents/guard.py"),
    }


def guard_registered(target):
    """True when the repository's Claude Code settings run the command guard before Bash."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
        return any(
            # no matcher and "*" both mean every tool
            {"Bash", "*", ""} & set((entry.get("matcher") or "").split("|"))
            and any(CLAUDE_GUARD in h.get("command", "") for h in entry["hooks"])
            for entry in data["hooks"]["PreToolUse"]
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


# one call of each kind the guard looks at besides Bash
GUARDED_TOOLS = ("PowerShell", "Edit", "Write", "NotebookEdit", "mcp__github__merge_pull_request")


def matcher_covers(matcher, tool):
    """Whether a hook `matcher` selects `tool`, as Claude Code reads it."""
    if matcher in ("", "*"):
        return True
    if re.fullmatch(r"[\w\- ,|]+", matcher):  # a list of exact names
        return tool in [name.strip() for name in re.split(r"[|,]", matcher)]
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


def guard_unseen(target):
    """The tools the repository's Claude Code settings do not run the command guard before."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
        matchers = [
            entry.get("matcher") or ""
            for entry in data["hooks"]["PreToolUse"]
            if any(CLAUDE_GUARD in h.get("command", "") for h in entry["hooks"])
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []  # `guard_registered` already says so
    return [tool for tool in GUARDED_TOOLS if not any(matcher_covers(m, tool) for m in matchers)]


def guard_unseen_message(tools):
    """What `doctor` and `sync` say when the guard is registered for Bash only, or not for all it reads."""
    names = ", ".join("MCP tools" if tool.startswith("mcp__") else tool for tool in tools)
    return (
        "%s: the guard does not run before %s" % (CLAUDE_SETTINGS, names),
        "copy the matchers of the factory's hooks entries (harnesses/claude-code/settings.json)",
    )


def guard_missing_message():
    """What `doctor` and `sync` say when the settings do not run the guard: (problem, what to do)."""
    return (
        "%s does not run the command guard" % CLAUDE_SETTINGS,
        "add the factory's hooks entry to it (harnesses/claude-code/settings.json)",
    )


def settings_gaps(target, shipped):
    """Which protections of the shipped Claude Code settings the repository's file lacks."""
    try:
        data = json.loads((target / CLAUDE_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    gaps = []
    try:
        if data["sandbox"]["enabled"] is not True:
            gaps.append("the sandbox")
    except (KeyError, TypeError):
        gaps.append("the sandbox")
    try:
        denied = set(data["permissions"]["deny"])
    except (KeyError, TypeError):
        denied = set()
    if not set(json.loads(shipped)["permissions"]["deny"]) <= denied:
        gaps.append("denied secret files")
    return gaps


def settings_gaps_message(gaps):
    """What `doctor` and `sync` say about those gaps: (problem, what to do)."""
    return (
        "%s lacks %s" % (CLAUDE_SETTINGS, " and ".join(gaps)),
        'merge the factory\'s "permissions" and "sandbox" entries into it '
        "(harnesses/claude-code/settings.json)",
    )
