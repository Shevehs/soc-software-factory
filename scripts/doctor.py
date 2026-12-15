"""`soc-factory doctor`: say what is missing or wrong in an installed repository.

`factory` is the installer module calling this one. Its names are read through it, never copied, so that
a test replacing one of them (`gh_api`, `list_rulesets`...) is seen here too.

Exit codes: 0 ready, 1 something must be fixed.
"""

import json
import os
import shlex

from check_protected_tests import owners_for, parse_codeowners


def run(f, args, log=print):
    """Report on --target, one line per finding; see the exit codes above."""
    target = f.target_dir(args.target)
    failures = 0
    ruleset_checked = False

    def report(level, text, hint=None):
        nonlocal failures
        log("%-4s  %s" % (level, f.clean(text)))  # names come from the target: print them inert
        if hint:
            log("      -> %s" % f.clean(hint))
        failures += level == "FAIL"

    lock = f.load_lock(target)
    if lock is None:
        report(
            "FAIL",
            "factory not installed here",
            "run: %s install --harness <tool> --target %s" % (f.cli(), shlex.quote(str(target))),
        )
        return 1
    params = lock["params"]
    drift = [rel for rel in sorted(lock["files"]) if not (target / rel).is_file()]
    changed = [
        rel
        for rel, digest_ in sorted(lock["files"].items())
        if not f.is_check_file(rel) and (target / rel).is_file() and f.file_digest(target / rel) != digest_
    ]
    if drift:
        report(
            "FAIL",
            "installed files are missing: %s" % ", ".join(drift),
            "run: %s update --target %s --restore" % (f.cli(), shlex.quote(str(target))),
        )
    else:
        report(
            "ok", "%d installed files present (factory %s)" % (len(lock["files"]), lock["factory_version"])
        )
    if changed:
        report("WARN", "locally modified: %s" % ", ".join(changed), "expected if you edited them on purpose")
    try:
        older = f.version_key(lock["factory_version"]) > f.version_key(f.read_source("VERSION").strip())
    except f.FactoryError:
        older = True
    if older:
        report(
            "FAIL", "installed by a newer or unknown factory version", "upgrade this command, then run again"
        )
    if params.get("no_ci") and any(os.path.lexists(target / n) for n in (f.WORKFLOW_PATH, ".github/factory")):
        report("FAIL", "%s says no CI, but guardrail files are present" % f.LOCK_PATH, "review the lock file")
    if not params.get("no_ci") and not params.get("vendor"):
        report(
            "WARN",
            "the workflow calls %s@%s: check that this is your factory"
            % (params.get("factory_repo"), params.get("sha")),
        )
    try:
        shipped = f.render(params)
    except (f.FactoryError, KeyError, TypeError, AttributeError, OSError) as exc:
        shipped = {}
        report("FAIL", "cannot rebuild the installed files from %s (%s)" % (f.LOCK_PATH, exc))
    # against what this command ships, not the lock: a pull request can edit both a check and its digest
    states = {
        rel: f.check_file_state(target / rel, rel, text)
        for rel, text in shipped.items()
        if f.is_check_file(rel)
    }
    different = sorted(rel for rel, state in states.items() if state == "different")
    if different:
        report(
            "FAIL",
            "checks differ from what this factory ships: %s" % ", ".join(different),
            "run: %s update --target %s; if a file was edited, delete it first and add --restore"
            % (f.cli(), shlex.quote(str(target))),
        )
    elif states:
        guards = {f.CLAUDE_GUARD, f.COPILOT_GUARD, f.COPILOT_HOOKS}
        what = "command guard matches" if set(states) <= guards else "workflow and checks match"
        report("ok", "%s what this factory ships" % what)
    if f.CLAUDE_GUARD in shipped and f.CLAUDE_GUARD in lock["files"] and not f.guard_registered(target):
        report("FAIL", *f.guard_missing_message())
    elif f.CLAUDE_GUARD in shipped and f.CLAUDE_GUARD in lock["files"] and f.guard_unseen(target):
        report("WARN", *f.guard_unseen_message(f.guard_unseen(target)))
    if params.get("tool") == "copilot":
        for problem, fix in f.hooks_switched_off(target):
            report("FAIL", problem, fix)
    settings = f.CLAUDE_SETTINGS  # a deleted file is already reported above
    if settings in shipped and settings in lock["files"] and (target / settings).is_file():
        gaps = f.settings_gaps(target, shipped[f.CLAUDE_SETTINGS])
        if gaps:
            problem, fix = f.settings_gaps_message(gaps)
            if (
                f.file_digest(target / f.CLAUDE_SETTINGS) == lock["files"][f.CLAUDE_SETTINGS]
            ):  # untouched: update it
                fix = "run: %s update --target %s" % (f.cli(), shlex.quote(str(target)))
            report("FAIL", problem, fix)
    if "optional-trailers" in states.values():
        report("WARN", "the workflow does not require trailers on every commit (rule 8)")
    every = sorted(set(shipped) | set(lock["files"]))
    unmerged = [rel + ".factory-new" for rel in every if os.path.lexists(target / (rel + ".factory-new"))]
    if unmerged:
        report("FAIL", "unresolved conflicts: %s" % ", ".join(unmerged), "merge each by hand, then delete it")
    untracked = sorted(rel for rel in shipped if rel not in lock["files"] and not f.is_check_file(rel))
    if untracked:
        report(
            "FAIL",
            "never installed by the factory: %s" % ", ".join(untracked),
            "run: %s update --target %s; to keep your own version add --keep PATH"
            % (f.cli(), shlex.quote(str(target))),
        )
    if not params.get("no_ci") and not params.get("tests"):
        report("WARN", "the project's tests are not run in CI")
    if params.get("no_ci"):
        report("WARN", "installed with --no-ci: nothing runs the guardrails")
    elif not (target / f.WORKFLOW_PATH).is_file():
        report(
            "FAIL",
            "no .github/workflows/guardrails.yml",
            "run: %s update --target %s --restore" % (f.cli(), shlex.quote(str(target))),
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
                "or delete %s and install again with the same options plus --codeowner" % f.LOCK_PATH,
            )
        else:
            rules = parse_codeowners(owners_file.read_text(encoding="utf-8", errors="replace"))
            paths = ["tests/test_example.py"] + [
                "/" + n for n in f.PROFILES.get(params.get("profile"), {}).get("protect", "").split()
            ]
            paths += [
                ".github/workflows/guardrails.yml",
                f.LOCK_PATH,
                owners_file.relative_to(target).as_posix(),
            ]
            if params.get("vendor"):
                paths += [n for n in shipped if f.is_check_file(n) and n != f.WORKFLOW_PATH]
            missing = [p.lstrip("/") for p in paths if not owners_for(p.lstrip("/"), rules)]
            if missing:
                report(
                    "FAIL",
                    "no specific CODEOWNERS owner for: %s" % ", ".join(missing),
                    "add a rule for each (a `*` rule does not count)",
                )
            else:
                report("ok", "CODEOWNERS has a specific owner for tests and protected files")
    if (target / ".git").exists() and not f.local_checks().hook_runs(target):
        report("WARN", "no pre-commit hook run by git in this clone (optional)", "%s hook install" % f.cli())
    if args.repo:
        if not f.REPO_RE.fullmatch(args.repo):
            raise f.FactoryError("--repo must look like OWNER/NAME")
        try:
            wanted = json.loads(f.read_source(f.RULESET_PATH))
            found = next(
                (r for r in f.list_rulesets(args.repo) if r.get("name") == wanted["name"]),
                None,
            )
            if found is None:
                report(
                    "FAIL",
                    "no ruleset %s on %s" % (wanted["name"], args.repo),
                    "run: %s github-setup --repo %s --apply" % (f.cli(), args.repo),
                )
            else:
                problems = f.ruleset_drift(
                    wanted, f.gh_api(["repos/%s/rulesets/%s" % (args.repo, found["id"])])
                )
                if problems:
                    report(
                        "FAIL",
                        "ruleset differs: %s" % "; ".join(problems),
                        "run: %s github-setup --repo %s --apply" % (f.cli(), args.repo),
                    )
                else:
                    report("ok", "ruleset %s matches" % wanted["name"])
            ruleset_checked = True
        except f.FactoryError as exc:
            report(
                "FAIL",
                "could not check the ruleset (%s)" % exc,
                "is gh installed and logged in (gh auth login)?",
            )
    elif params.get("level") != "starter":
        report(
            "WARN", "GitHub ruleset not checked", "add --repo OWNER/NAME (the ruleset is what blocks merging)"
        )
    if failures:
        log("not ready: fix the FAIL lines above")
    elif params.get("level") == "starter" or ruleset_checked:
        log("ready")
    else:
        log("files ready; the GitHub ruleset was not verified, so nothing blocks merging yet")
    return 1 if failures else 0
