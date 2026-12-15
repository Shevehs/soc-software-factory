"""`soc-factory doctor`: say what is missing or wrong in an installed repository.

Names from the other modules are read through their module (`github.gh_api`, `github.list_rulesets`...),
never copied, so that a test replacing one of them in its module is seen here too.

Exit codes: 0 ready, 1 something must be fixed.
"""

import json
import os
import re
import shlex
from urllib.parse import quote

from check_protected_tests import owners_for, parse_codeowners

from soc_factory import copies, errors, integrity, lockfile, options, paths, profiles, render
from soc_factory.diagnostics import local_check
from soc_factory.harnesses import claude_code, copilot
from soc_factory.integrations import git, github

SCAN_STEP_RE = re.compile(r"^\s*-?\s*uses:\s*\S*/actions/(deps|sast)(@\S*)?\s*(#.*)?$")
SCANS = (
    ("deps", "no dependency scan in the workflow (the deps step is off)"),
    ("sast", "no code scan in the workflow (the sast step is off)"),
)


def scans_on(workflow_text):
    """Return the set of factory scan steps ("deps", "sast") switched on in `workflow_text`.

    Commented-out steps do not count.
    """
    found = set()
    for line in integrity.significant_lines(workflow_text):
        match = SCAN_STEP_RE.match(line)
        if match:
            found.add(match.group(1))
    return found


def branch_rules(repo):
    """Every rule in force on the default branch of `repo`, as GitHub resolves them.

    GitHub matches the branch itself (`~DEFAULT_BRANCH`, `~ALL`, a name or a pattern, exclusions), and
    includes the rulesets inherited from an organisation; only active rules are returned.
    """
    branch = (github.gh_api(["repos/%s" % repo]) or {}).get("default_branch")
    if not branch:
        raise errors.FactoryError("GitHub gave no default branch for %s" % repo)
    found, page = [], 1
    while True:
        path = "repos/%s/rules/branches/%s?per_page=100&page=%d" % (repo, quote(branch, safe=""), page)
        batch = github.gh_api([path]) or []
        if not isinstance(batch, list):
            raise errors.FactoryError("unexpected answer from GitHub for the rules of %s" % branch)
        found += batch
        if len(batch) < 100:
            return found
        page += 1


def two_reviewer_rule(rules):
    """True when the rules of a branch ask for a second reviewer.

    That is two approvals, or one approval plus a required reviewer team (GitHub's `required_reviewers`,
    the second C3 reviewer of the factory's ADR 0012). Several rulesets add up, as on GitHub: the highest
    number of approvals of any of them, and a team from any of them.
    """
    pulls = [r.get("parameters") or {} for r in rules if r.get("type") == "pull_request"]
    approvals = max([p.get("required_approving_review_count") or 0 for p in pulls], default=0)
    team = any(
        (t.get("minimum_approvals") or 0) >= 1 for p in pulls for t in p.get("required_reviewers") or []
    )
    return approvals >= 2 or (approvals >= 1 and team)


def check_github(repo, report, from_origin):
    """Check the rulesets of `repo` on GitHub; return True when the factory ruleset was read."""
    checked = False
    try:
        wanted = json.loads(paths.read_source(github.RULESET_PATH))
        listed = github.list_rulesets(repo)
        found = next((r for r in listed if r.get("name") == wanted["name"]), None)
        if found is None:
            report(
                "FAIL",
                "no ruleset %s on %s" % (wanted["name"], repo),
                "run: %s github-setup --repo %s --apply" % (paths.cli(), repo),
            )
        else:
            problems = github.ruleset_drift(
                wanted, github.gh_api(["repos/%s/rulesets/%s" % (repo, found["id"])])
            )
            if problems:
                report(
                    "FAIL",
                    "ruleset differs: %s" % "; ".join(problems),
                    "run: %s github-setup --repo %s --apply" % (paths.cli(), repo),
                )
            else:
                report("ok", "ruleset %s matches" % wanted["name"])
        checked = True
    except errors.FactoryError as exc:
        report(
            "FAIL",
            "could not check the ruleset (%s)" % exc,
            "is gh installed and logged in (gh auth login)?"
            + (" Or run with --offline." if from_origin else ""),
        )
    if checked:
        try:  # advisory: rules it cannot read are a warning, never a failure
            if not two_reviewer_rule(branch_rules(repo)):
                report(
                    "WARN",
                    "no ruleset requires a second reviewer: C3 changes rely on people to ask for one",
                    "with an organisation team, require it on the C3 paths (the factory's ADR 0012)",
                )
        except errors.FactoryError as exc:
            report("WARN", "could not read the rules of the default branch (%s)" % exc)
    return checked


def run(args, log=print):
    """Report on --target, one line per finding; see the exit codes above."""
    target = git.target_dir(args.target)
    failures = 0
    ruleset_checked = False

    def report(level, text, hint=None):
        nonlocal failures
        log("%-4s  %s" % (level, errors.clean(text)))  # names come from the target: print them inert
        if hint:
            log("      -> %s" % errors.clean(hint))
        failures += level == "FAIL"

    lock = lockfile.load_lock(target)
    if lock is None:
        report(
            "FAIL",
            "factory not installed here",
            "run: %s install --harness <tool> --target %s" % (paths.cli(), shlex.quote(str(target))),
        )
        return 1
    params = lock["params"]
    drift = [rel for rel in sorted(lock["files"]) if not (target / rel).is_file()]
    changed = [
        rel
        for rel, digest_ in sorted(lock["files"].items())
        if not integrity.is_check_file(rel)
        and (target / rel).is_file()
        and integrity.file_digest(target / rel) != digest_
    ]
    if drift:
        report(
            "FAIL",
            "installed files are missing: %s" % ", ".join(drift),
            "run: %s update --target %s --restore" % (paths.cli(), shlex.quote(str(target))),
        )
    else:
        report(
            "ok", "%d installed files present (factory %s)" % (len(lock["files"]), lock["factory_version"])
        )
    if changed:
        report("WARN", "locally modified: %s" % ", ".join(changed), "expected if you edited them on purpose")
    try:
        older = lockfile.version_key(lock["factory_version"]) > lockfile.version_key(
            paths.read_source("VERSION").strip()
        )
    except errors.FactoryError:
        older = True
    if older:
        report(
            "FAIL", "installed by a newer or unknown factory version", "upgrade this command, then run again"
        )
    if params.get("no_ci") and any(
        os.path.lexists(target / n) for n in (copies.WORKFLOW_PATH, ".github/factory")
    ):
        report(
            "FAIL",
            "%s says no CI, but guardrail files are present" % lockfile.LOCK_PATH,
            "review the lock file",
        )
    if not params.get("no_ci") and not params.get("vendor"):
        report(
            "WARN",
            "the workflow calls %s@%s: check that this is your factory"
            % (params.get("factory_repo"), params.get("sha")),
        )
    try:
        shipped = render.render(params)
    except (errors.FactoryError, KeyError, TypeError, AttributeError, OSError) as exc:
        shipped = {}
        report("FAIL", "cannot rebuild the installed files from %s (%s)" % (lockfile.LOCK_PATH, exc))
    # against what this command ships, not the lock: a pull request can edit both a check and its digest
    states = {
        rel: integrity.check_file_state(target / rel, rel, text)
        for rel, text in shipped.items()
        if integrity.is_check_file(rel)
    }
    different = sorted(rel for rel, state in states.items() if state == "different")
    if different:
        report(
            "FAIL",
            "checks differ from what this factory ships: %s" % ", ".join(different),
            "run: %s update --target %s; if a file was edited, delete it first and add --restore"
            % (paths.cli(), shlex.quote(str(target))),
        )
    elif states:
        guards = {claude_code.CLAUDE_GUARD, copilot.COPILOT_GUARD, copilot.COPILOT_HOOKS}
        what = "command guard matches" if set(states) <= guards else "workflow and checks match"
        report("ok", "%s what this factory ships" % what)
    if (
        claude_code.CLAUDE_GUARD in shipped
        and claude_code.CLAUDE_GUARD in lock["files"]
        and not claude_code.guard_registered(target)
    ):
        report("FAIL", *claude_code.guard_missing_message())
    elif (
        claude_code.CLAUDE_GUARD in shipped
        and claude_code.CLAUDE_GUARD in lock["files"]
        and claude_code.guard_unseen(target)
    ):
        report("WARN", *claude_code.guard_unseen_message(claude_code.guard_unseen(target)))
    if params.get("tool") == "copilot":
        for problem, fix in copilot.hooks_switched_off(target):
            report("FAIL", problem, fix)
    settings = claude_code.CLAUDE_SETTINGS  # a deleted file is already reported above
    if settings in shipped and settings in lock["files"] and (target / settings).is_file():
        gaps = claude_code.settings_gaps(target, shipped[claude_code.CLAUDE_SETTINGS])
        if gaps:
            problem, fix = claude_code.settings_gaps_message(gaps)
            if (
                integrity.file_digest(target / claude_code.CLAUDE_SETTINGS)
                == lock["files"][claude_code.CLAUDE_SETTINGS]
            ):  # untouched: update it
                fix = "run: %s update --target %s" % (paths.cli(), shlex.quote(str(target)))
            report("FAIL", problem, fix)
    if "optional-trailers" in states.values():
        report("WARN", "the workflow does not require trailers on every commit (rule 8)")
    every = sorted(set(shipped) | set(lock["files"]))
    unmerged = [rel + ".factory-new" for rel in every if os.path.lexists(target / (rel + ".factory-new"))]
    if unmerged:
        report("FAIL", "unresolved conflicts: %s" % ", ".join(unmerged), "merge each by hand, then delete it")
    untracked = sorted(
        rel for rel in shipped if rel not in lock["files"] and not integrity.is_check_file(rel)
    )
    if untracked:
        report(
            "FAIL",
            "never installed by the factory: %s" % ", ".join(untracked),
            "run: %s update --target %s; to keep your own version add --keep PATH"
            % (paths.cli(), shlex.quote(str(target))),
        )
    if not params.get("no_ci") and not params.get("tests"):
        report("WARN", "the project's tests are not run in CI")
    if params.get("no_ci"):
        report("WARN", "installed with --no-ci: nothing runs the guardrails")
    elif not (target / copies.WORKFLOW_PATH).is_file():
        report(
            "FAIL",
            "no .github/workflows/guardrails.yml",
            "run: %s update --target %s --restore" % (paths.cli(), shlex.quote(str(target))),
        )
    elif params.get("level") != "starter":  # the starter workflow has no scan step to switch on
        on = scans_on((target / copies.WORKFLOW_PATH).read_text(encoding="utf-8", errors="replace"))
        for name, text in SCANS:
            if name not in on:
                report(
                    "WARN",
                    text,
                    "uncomment it where GitHub Advanced Security is available; another scanner does not "
                    "silence this warning (guardrails/github/README.md)",
                )
    policy_file = target / render.REPO_POLICY
    if render.REPO_POLICY in lock["files"] and policy_file.is_file():
        try:
            import check_trailers  # beside this module; it also reads the factory's shared policy

            check_trailers.parse_repo_policy(policy_file.read_text(encoding="utf-8", errors="replace"))
        except SystemExit as exc:  # the shared policy of the installed command is unusable
            report("FAIL", "the installed soc-factory cannot read its own policy (%s)" % exc, "reinstall it")
        except (ValueError, AttributeError) as exc:
            report(
                "FAIL",
                "%s is not valid: %s" % (render.REPO_POLICY, exc),
                "the trailer check fails on every pull request until it is fixed",
            )
    todo = (
        (target / "AGENTS.md").read_text(encoding="utf-8", errors="replace")
        if (target / "AGENTS.md").is_file()
        else ""
    )
    if "TODO" in todo:
        report(
            "WARN",
            "AGENTS.md still has TODO sections",
            "complete them (build, test and lint commands, architecture)",
        )
    if params.get("vendor") and params.get("level") == "starter":
        report(
            "WARN",
            "vendored checks live in .github/: a pull request can edit them and pass its own check",
            "use the standard level with CODEOWNERS on /.github/, or install with --pinned-actions",
        )
    if params.get("level") != "starter" and not params.get("no_ci"):
        owners_file = next(
            (
                target / n
                for n in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
                if (target / n).is_file()
            ),
            None,
        )
        if owners_file is None:
            report(
                "FAIL",
                "no CODEOWNERS file",
                "rule 4 needs a specific owner: write .github/CODEOWNERS, "
                "or delete %s and install again with the same options plus --codeowner" % lockfile.LOCK_PATH,
            )
        else:
            rules = parse_codeowners(owners_file.read_text(encoding="utf-8", errors="replace"))
            owned = ["tests/test_example.py"] + [
                "/" + n for n in profiles.PROFILES.get(params.get("profile"), {}).get("protect", "").split()
            ]
            owned += [
                ".github/workflows/guardrails.yml",
                lockfile.LOCK_PATH,
                owners_file.relative_to(target).as_posix(),
            ]
            if render.REPO_POLICY in shipped:
                owned.append(render.REPO_POLICY)
            if params.get("vendor"):
                owned += [n for n in shipped if integrity.is_check_file(n) and n != copies.WORKFLOW_PATH]
            missing = [p.lstrip("/") for p in owned if not owners_for(p.lstrip("/"), rules)]
            if missing:
                report(
                    "FAIL",
                    "no specific CODEOWNERS owner for: %s" % ", ".join(missing),
                    "add a rule for each (a `*` rule does not count)",
                )
            else:
                report("ok", "CODEOWNERS has a specific owner for tests and protected files")
    if (target / ".git").exists() and not local_check.hook_runs(target):
        report(
            "WARN", "no pre-commit hook run by git in this clone (optional)", "%s hook install" % paths.cli()
        )
    repo, from_origin = args.repo, False
    if repo is None and not args.offline and params.get("level") != "starter" and (target / ".git").exists():
        try:  # the repository's own origin: GitHub is called without --repo (ADR 0001)
            repo, from_origin = github.origin_repository(target), True
            log("repository: %s (from origin; --offline to skip GitHub)" % repo)
        except errors.FactoryError:
            pass  # no origin on github.com: reported as not checked below
    if repo:
        if not options.REPO_RE.fullmatch(repo):
            raise errors.FactoryError("--repo must look like OWNER/NAME")
        # a github.com origin is looked up on github.com, whatever GH_HOST says
        with github.github_com(from_origin):
            ruleset_checked = check_github(repo, report, from_origin)
    elif params.get("level") != "starter":
        report(
            "WARN",
            "GitHub ruleset not checked%s, nor whether C3 gets a second reviewer"
            % (" (--offline)" if args.offline else ""),
            "without --offline, in a clone whose origin is on github.com, or with --repo OWNER/NAME "
            "(the ruleset is what blocks merging)",
        )
    if failures:
        log("not ready: fix the FAIL lines above")
    elif params.get("level") == "starter" or ruleset_checked:
        log("ready")
    else:
        log("files ready; the GitHub ruleset was not verified, so nothing blocks merging yet")
    return 1 if failures else 0
