"""The files an install writes, rendered from the shipped templates."""

import re

from soc_factory import copies, errors, harnesses, options, paths, profiles
from soc_factory.harnesses import claude_code, copilot

REPO_POLICY = ".factory/policy.json"  # the paths that raise the class, the team's to edit (ADR 0012)


def finish_workflow(text, params):
    """Replace the template markers with the profile's steps, or drop them."""
    profile = params.get("profile")
    starter = params.get("level") == "starter"
    out = []
    for line in text.split("\n"):
        marker = line.strip()
        if starter and marker.startswith("# deps and sast:"):
            break  # starter level: nothing after the three checks (the scans and their note included)
        if starter and marker.startswith("- uses:"):
            match = re.search(r"/actions/([a-z-]+)(?:@|$)", line)
            if match and match.group(1) not in copies.STARTER_ACTIONS and match.group(1) != "checkout":
                continue  # starter level: no protected-tests (it needs CODEOWNERS)
        if marker == "# {{PROTECT}}":
            if profile:
                out += ["        with:", '          protect: "%s"' % profiles.PROFILES[profile]["protect"]]
        elif marker == "# {{PROFILE_STEPS}}":
            if profile:
                out += [
                    "      - uses: %s" % copies.action_ref(params, "lint-python"),
                    "        with:",
                    "          scope: %s" % ("all" if params.get("scaffold") else "changed"),
                    '          ruff-version: "%s"' % profiles.RUFF_VERSION,
                ]
        elif marker == "# {{SAST}}":
            out += [
                "      - uses: %s" % copies.action_ref(params, "sast"),
                "        with:",
                "          scope: %s" % ("all" if params.get("scaffold") else "changed"),
                '          bandit-version: "%s"' % profiles.BANDIT_VERSION,
            ]
        else:
            out.append(line)
    return "\n".join(out)


def render(params):
    """Return {relative path: content} for the given parameters."""
    options.validate(params)
    tool = params["tool"]
    without = {harnesses.RENAMED.get(name, name) for name in params.get("without") or []}
    if params.get("profile") == "python":
        commands = (
            "```bash\nmake check    # ruff lint, format check, unit tests\n"
            "make format   # apply ruff fixes and formatting\n```"
        )
    else:
        commands = "<!-- TODO: build, test and lint commands of this repository -->"
    agents = paths.read_source("assets/templates/AGENTS.md.template")
    files = {
        "AGENTS.md": agents.replace("{{TOOL}}", tool).replace("{{COMMANDS}}", commands),
        ".github/pull_request_template.md": paths.read_source("assets/templates/pull_request_template.md"),
    }
    if params.get("profile"):
        files.update(profiles.profile_files(params))
    if tool == "claude-code":
        files["CLAUDE.md"] = "@AGENTS.md\n"
        files.update(claude_code.claude_files(params))
        for name in harnesses.installed_agents():
            if name[: -len(".md")] in without:
                continue
            files[".claude/agents/" + name] = paths.read_source("assets/agents/" + name)
    elif tool == "copilot":
        files[".github/copilot-instructions.md"] = "Read and follow AGENTS.md at the repository root.\n"
        files[copilot.COPILOT_HOOKS] = paths.read_source("harnesses/copilot/hooks.json")
        files[copilot.COPILOT_GUARD] = paths.read_source("guardrails/agents/guard.py")
        for name in harnesses.installed_agents():
            stem = name[: -len(".md")]
            if stem not in without:  # Copilot accepts the tool names Claude Code uses
                files[".github/agents/%s.agent.md" % stem] = paths.read_source("assets/agents/" + name)
    if tool in harnesses.SKILL_DIRS:  # Genie Code does not load skills from a repository
        for skill in harnesses.installed_skills():
            if skill in without:
                continue
            base = "%s/%s" % (harnesses.SKILL_DIRS[tool], skill)
            for rel in harnesses.skill_files(skill):
                try:
                    files["%s/%s" % (base, rel)] = paths.read_source("assets/skills/%s/%s" % (skill, rel))
                except UnicodeDecodeError:
                    raise errors.FactoryError(
                        "skill %s: %s is not UTF-8 text; the installer copies text only" % (skill, rel)
                    ) from None
    if not params.get("no_ci"):
        workflow = paths.read_source("guardrails/github/templates/guardrails.yml")
        workflow = "\n".join(
            line
            for line in workflow.split("\n")
            if not line.startswith("# Copy to") and not line.startswith("# Replace OWNER")
        )
        where = (
            "The factory actions are copied under .github/factory/ and .github/scripts/;\n"
            "# the third-party actions they call are pinned to commits too.\n"
            if params.get("vendor")
            else "The factory actions are pinned to a commit SHA;\n"
            "# the third-party actions they call are those the factory had at that commit.\n"
        )
        workflow = ("# Installed by soc-software-factory (scripts/factory.py). " + where) + workflow.lstrip(
            "\n"
        )
        workflow = re.sub(
            r"OWNER/soc-software-factory/\.github/actions/([a-z-]+)@<SHA>",
            lambda m: copies.action_ref(params, m.group(1)),
            workflow,
        )
        files[copies.WORKFLOW_PATH] = finish_workflow(workflow, params)
        files[REPO_POLICY] = paths.read_source("assets/templates/factory-policy.json")
        if params.get("tests"):
            files[copies.WORKFLOW_PATH] = profiles.add_tests_job(files[copies.WORKFLOW_PATH], params)
        if params.get("vendor"):
            files.update(copies.vendor_files(params))
    if params.get("codeowners_org") or params.get("codeowner"):
        files[".github/CODEOWNERS"] = codeowners_text(params, tool)
    return files


def codeowners_text(params, tool):
    """CODEOWNERS from the template: teams under an org, or a single owner for every rule.

    Lines for the tool adapter and for the profile's protected files are added only when
    those files are installed, so the rule 4 check finds a specific owner for each of them.
    """
    text = paths.read_source("guardrails/github/codeowners/CODEOWNERS.template")
    lines = [line for line in text.split("\n") if not line.startswith(("/CLAUDE.md", "**/CLAUDE.md"))]
    guard = "@ORG/security-owners"
    extra = []
    if tool == "claude-code":
        extra.extend((path, guard) for path in ("/CLAUDE.md", "**/CLAUDE.md", "/.claude/", "**/.claude/"))
    elif tool == "codex":
        extra.extend((path, guard) for path in ("/.agents/", "**/.agents/"))
    elif tool == "copilot":  # Copilot also reads .claude/settings*.json, which can switch its hooks off
        extra.extend((path, guard) for path in ("/.claude/", "**/.claude/"))
    if params.get("profile"):
        extra.extend(("/" + name, guard) for name in profiles.PROFILES[params["profile"]]["protect"].split())
    for path, owner in extra:
        lines.insert(len(lines) - 1 if lines and not lines[-1] else len(lines), "%-23s %s" % (path, owner))
    text = "\n".join(lines)
    if params.get("codeowner"):
        for team in ("code-owners", "test-owners", "security-owners"):
            text = text.replace("@ORG/" + team, params["codeowner"])
        text = text.replace(
            "Replace the placeholders with real teams (never individual accounts only).",
            "Single owner for every rule: fine for a test repository, not for real use.",
        )
        return text
    return text.replace("@ORG/", "@%s/" % params["codeowners_org"])
