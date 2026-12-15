"""install, update, verify and upgrade: writing the rendered files and retiring old ones."""

import os
import subprocess
from pathlib import PurePosixPath

from soc_factory import copies, errors, harnesses, integrity, lockfile, options, paths, profiles, render
from soc_factory.integrations import git


def sync(target, files, locked, dry_run, log, restore=False):
    """Apply rendered files to the target.

    Args:
        target: target directory (Path).
        files: {relative path: new content}.
        locked: {relative path: digest} currently recorded in the lock file.
        dry_run: log only, write nothing.
        log: callable receiving one line per action.
        restore: recreate locked files that were deleted (otherwise they are reported).

    Returns:
        (new locked map, number of files needing attention). Existing files are never
        overwritten unless they are unmodified since the last install.
    """
    conflicts = 0
    new_locked = dict(locked)
    for rel in files:  # validate every destination before the first write: no half installs
        integrity.check_dest(target, rel)
        integrity.check_dest(target, rel + ".factory-new")
    integrity.check_dest(target, lockfile.LOCK_PATH)
    for rel, content in sorted(files.items()):
        path = target / rel
        wanted = integrity.digest(content)
        if not os.path.lexists(path):
            if rel in locked and not restore:
                conflicts += 1
                log("missing  %s (deleted since install; use --restore to recreate)" % rel)
                continue
            log("create   %s" % rel)
            integrity.write(target, rel, content, dry_run)
            new_locked[rel] = wanted
            continue
        disk = integrity.file_digest(path)
        if rel not in locked:
            if disk == wanted:
                log("adopt    %s (identical)" % rel)
                new_locked[rel] = wanted
            else:
                conflicts += 1
                log("conflict %s exists and differs; new version in %s.factory-new" % (rel, rel))
                integrity.write(target, rel + ".factory-new", content, dry_run)
        elif wanted == locked[rel]:
            log("ok       %s%s" % (rel, "" if disk == wanted else " (local edits kept, template unchanged)"))
        elif disk == locked[rel]:
            log("update   %s" % rel)
            integrity.write(target, rel, content, dry_run)
            new_locked[rel] = wanted
        elif disk == wanted:
            log("adopt    %s (local edit equals new version)" % rel)
            new_locked[rel] = wanted
        else:
            conflicts += 1
            log("conflict %s modified locally; new version in %s.factory-new" % (rel, rel))
            integrity.write(target, rel + ".factory-new", content, dry_run)
    return new_locked, conflicts


def retire(target, files, locked, dry_run, log):
    """Remove the skills and sub-agents that are no longer rendered, unless someone edited them.

    Args:
        target: target directory (Path).
        files: {relative path: content} rendered now.
        locked: {relative path: digest} of the lock file; retired assets are dropped from it.
        dry_run: log only, delete nothing.
        log: callable receiving one line per action.
    """
    for rel in sorted(locked):
        if rel in files or not harnesses.is_asset(rel):
            continue
        path = target / rel
        if not os.path.lexists(path):
            log("forget   %s (no longer installed, already deleted)" % errors.clean(rel))
        else:
            try:
                integrity.check_dest(target, rel)  # never delete through a link
                untouched = integrity.file_digest(path) == locked[rel]
            except (errors.FactoryError, OSError):
                untouched = False
            if untouched:
                log("remove   %s (no longer installed)" % errors.clean(rel))
                if not dry_run:
                    path.unlink()
                    remove_empty_folders(target, rel)
            else:
                log("kept     %s (edited: yours now; delete it if you do not want it)" % errors.clean(rel))
        del locked[rel]


def remove_empty_folders(target, rel):
    """Remove the folders that the removal of `rel` left empty.

    Its own folder and, for a file of a skill, each one above it up to the skill's folder (ADR 0013). A folder
    that holds anything else stays.
    """
    stop_at = next((d for d in harnesses.SKILL_DIRS.values() if rel.startswith(d + "/")), None)
    folder = PurePosixPath(rel).parent
    try:
        while True:
            (target / folder).rmdir()
            folder = folder.parent
            if stop_at is None or folder.as_posix() == stop_at:  # a sub-agent: its own folder only
                break
    except OSError:  # not empty, or not a folder
        pass


def retire_test_files(target, files, locked, dry_run, log):
    """Remove the unmodified runner and action once tests are turned off: lint would no longer skip them."""
    if "/actions/tests" in integrity.workflow_text(
        target, files, locked, dry_run
    ):  # deleting them would break the job that calls them
        log(
            "your workflow still runs the tests: merge %s.factory-new by hand, then update again"
            % copies.WORKFLOW_PATH
        )
        return
    for rel in (
        "%s/%s" % (copies.VENDOR_SCRIPTS, copies.TEST_SCRIPT),
        copies.VENDOR_ACTIONS[2:] + "/tests/action.yml",
    ):
        path = target / rel
        if rel in files or rel not in locked or os.path.islink(path) or not path.is_file():
            continue
        if integrity.file_digest(path) != locked[rel]:
            log("kept (you changed it): %s" % rel)
            continue
        log("remove %s" % rel)
        del locked[rel]
        if not dry_run:
            path.unlink()


def cmd_install(args, log=print):
    """Install the assets into --target; exit 2 when some files conflict, 1 on error."""
    target = git.target_dir(args.target)
    if args.target is None:
        log("target: %s" % errors.clean(target))
    if lockfile.load_lock(target) is not None:
        raise errors.FactoryError("already installed here: use `update`")
    params = options.params_from_args(args, target, log)
    files = render.render(params)
    for warning in options.checkout_warnings(params):
        log(warning)
    locked, conflicts = sync(target, files, {}, args.dry_run, log)
    if not args.dry_run:
        lockfile.save_lock(target, params, locked)
    return 2 if conflicts else 0


def cmd_update(args, log=print):
    """Re-render with the locked parameters (optionally a new SHA); exit 2 on conflicts."""
    target = git.target_dir(args.target)
    lock = lockfile.load_lock(target)
    if lock is None:
        raise errors.FactoryError("no lock file: run `install` first")
    if args.target is None:
        log("target: %s" % errors.clean(target))
    current = paths.read_source("VERSION").strip()
    if (
        lockfile.version_key(lock["factory_version"]) > lockfile.version_key(current)
        and not args.allow_downgrade
    ):
        raise errors.FactoryError(
            "installed by factory %s, this command is %s: upgrade it, or pass --allow-downgrade"
            % (errors.clean(lock["factory_version"]), current)
        )
    params = dict(lock["params"])
    had_tests, python_before = params.get("tests"), params.get("test_python")
    for key, value in (("sha", args.sha), ("factory_repo", args.factory_repo)):
        if value:
            params[key] = value
    params.update(options.without_params(args.without, params.get("without") or []))
    if args.no_tests:
        params.pop("tests", None)
        params["no_tests"] = True
    elif not (params.get("no_tests") or params.get("tests") or params.get("no_ci")) and profiles.has_tests(
        target
    ):
        if params.get("vendor") or args.sha:
            params["tests"] = True
        else:  # the pinned commit may not have the action
            log("tests/ found: to run them in CI, update with --sha <factory commit with the tests action>")
    if params.get("tests"):
        params["test_python"] = profiles.detect_python(target, params.get("python_target"), log)
    files = render.render(params)
    for warning in options.checkout_warnings(params):
        log(warning)
    previous = dict(lock["files"])
    for rel in args.keep or []:
        path = target / rel
        if rel not in files or os.path.islink(path) or not path.is_file():
            raise errors.FactoryError(
                "--keep %s: not a file this factory installs, or it is missing" % errors.clean(rel)
            )
        if integrity.is_check_file(rel) and integrity.check_file_state(path, rel, files[rel]) == "different":
            raise errors.FactoryError("--keep %s: doctor does not accept an edited check" % errors.clean(rel))
        previous[rel] = integrity.digest(files[rel])  # your version stands until the factory's file changes
    locked, conflicts = sync(target, files, previous, args.dry_run, log, restore=args.restore)
    retire(target, files, locked, args.dry_run, log)
    if params.get("no_tests"):
        retire_test_files(target, files, locked, args.dry_run, log)
    python = params.get("test_python")
    if had_tests and python_before and python != python_before:
        if 'python-version: "%s"' % python in integrity.workflow_text(target, files, locked, args.dry_run):
            log("tests now run on Python %s (was %s)" % (python, python_before))
        else:
            log(
                "tests should run on Python %s: merge %s.factory-new by hand" % (python, copies.WORKFLOW_PATH)
            )
    if params.get("tests") and not had_tests:
        if "needs: tests" in integrity.workflow_text(target, files, locked, args.dry_run):
            log("tests/ found: CI now runs them (--no-tests to turn this off)")
        elif not (target / copies.WORKFLOW_PATH).is_file():
            log("tests/ found: run update --restore to recreate %s and run them" % copies.WORKFLOW_PATH)
        else:
            log(
                "tests/ found, but your workflow differs: merge %s.factory-new by hand" % copies.WORKFLOW_PATH
            )
    if not args.dry_run:
        lockfile.save_lock(target, params, locked)
    return 2 if conflicts else 0


def cmd_verify(args, log=print):
    """Report missing or locally modified installed files; exit 1 on any drift."""
    target = git.target_dir(args.target)
    lock = lockfile.load_lock(target)
    if lock is None:
        raise errors.FactoryError("no lock file: nothing installed")
    drift = 0
    for rel, expected in sorted(lock["files"].items()):
        path = target / rel
        if os.path.islink(path) or not path.is_file():
            drift += 1
            log("missing  %s" % errors.clean(rel))
        elif integrity.file_digest(path) != expected:
            drift += 1
            log("modified %s" % errors.clean(rel))
        else:
            log("ok       %s" % errors.clean(rel))
    log("factory %s (source %s)" % (errors.clean(lock["factory_version"]), errors.clean(lock["source_ref"])))
    return 1 if drift else 0


def cmd_upgrade(args, log=print):
    """Reinstall the command with uv, at a commit of the repository it was installed from."""
    url, commit = git.install_record() if paths.PACKAGED else ("", "")
    if not commit:
        raise errors.FactoryError(
            "`upgrade` works for a command installed from git (uv tool install git+URL@commit); "
            "otherwise update your copy of the factory and reinstall it"
        )
    wanted = args.to
    if not wanted:
        # run beside the package, not under the config of the repository the caller is in
        heads = git.git(paths.HERE, "ls-remote", "--", url, "HEAD").split()
        wanted = heads[0] if heads else ""
    if not options.SHA_RE.fullmatch(wanted):
        raise errors.FactoryError("--to must be a full commit SHA, never a branch or tag")
    if wanted == commit:
        log("already at %s" % commit)
        return 0
    secret = git.holds_secret(url)  # never print credentials held in the URL, nor let uv print them
    shown = "<address with a credential>" if secret else url
    log("%s -> %s: uv tool install --force git+%s@%s" % (commit, wanted, shown, wanted))
    if args.dry_run:
        return 0
    try:
        proc = subprocess.run(
            ["uv", "tool", "install", "--force", "git+%s@%s" % (url, wanted)],
            **({"capture_output": True, "text": True} if secret else {}),
        )
    except FileNotFoundError:
        raise errors.FactoryError("uv is not installed or not on PATH") from None
    if proc.returncode != 0:
        hidden = " (its output is not shown: the address holds a credential)" if secret else ""
        raise errors.FactoryError("uv tool install failed" + hidden)
    log("upgraded; run `soc-factory update --target <repository>` to bring a repository up to date")
    return 0
