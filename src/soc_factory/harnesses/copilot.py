"""Copilot: its hooks and the command guard it runs."""

import json
import os

COPILOT_GUARD = ".github/hooks/guard.py"
COPILOT_HOOKS = ".github/hooks/factory-guard.json"


# repository settings Copilot reads: `disableAllHooks` in any of them skips the guard
COPILOT_SWITCH_FILES = (
    ".github/copilot/settings.json",
    ".github/copilot/settings.local.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
)


def hooks_switched_off(target):
    """What `doctor` and `sync` say about each settings file that skips the hooks, or may: (problem, fix)."""
    found = []
    for rel in COPILOT_SWITCH_FILES:
        path = target / rel
        if not os.path.lexists(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            found.append(("%s cannot be read: it may switch the hooks off" % rel, "make it valid JSON"))
            continue
        if data.get("disableAllHooks", False) is not False:
            found.append(("%s sets disableAllHooks: the command guard does not run" % rel, "remove that key"))
    return found
