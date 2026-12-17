"""Install, verify and update factory assets in a target repository.

    soc-factory install --tool claude-code --target ../repo \
        --factory-repo my-org/soc-software-factory --sha <40-hex commit>
    soc-factory verify  --target ../repo
    soc-factory update  --target ../repo [--sha <new commit>]
    soc-factory init    --target ../repo --harness codex [--commit|--push --assisted none]
    soc-factory doctor  --target ../repo [--repo OWNER/NAME | --offline]
    soc-factory sync    --target ../repo
    soc-factory github-setup --repo OWNER/NAME [--apply]

From a clone, `python3 scripts/factory.py` runs the same command. This module holds the parser, main() and
the commands that only pass on to their module (ADR 0013).

Design: no telemetry, no hidden network access (docs/adr/0001). Files are copied or
rendered into the target so the change is reviewable as a normal diff. Existing files
are never overwritten: a conflicting file is left alone and the new version is written
next to it as <file>.factory-new. The lock file .factory/lock.json records the installed
version, the parameters, and the SHA-256 of every installed file, so `verify` detects
local changes and `update` only overwrites files that were not modified.
"""

import argparse
import sys

from soc_factory import errors, harnesses, init, installer, options, paths, profiles
from soc_factory.integrations import git, github

TARGET_HELP = "repository to work on (default: the git repository you are in)"
NO_TESTS_HELP = "do not run the project's Python tests in CI, and remember it"
WITHOUT_HELP = "do not install this skill or sub-agent, and remember it (repeatable)"


def cmd_check(args, log=print):
    """Run the fast checks on what is staged; exit 1 on a failure, 2 when a check could not run."""
    if not args.staged:
        raise errors.FactoryError("only `check --staged` is built so far; CI runs the other checks")
    from soc_factory.diagnostics import local_check

    return local_check.check_staged(args.target, errors.FactoryError, log)


def cmd_sync(args, log=print):
    """Say the next step to bring a repository up to date; change nothing. Exit 0, 1 (a step) or 2."""
    from soc_factory.diagnostics import sync_report

    try:
        return sync_report.report(args, log)
    except errors.FactoryError as exc:  # exit 1 means "a step is left": what cannot be read is 2
        log("not checked: %s" % errors.clean(exc))
        return 2


def cmd_hook(args, log=print):
    """Install or remove the optional git pre-commit hook of this clone."""
    from soc_factory.diagnostics import local_check

    if args.action == "uninstall":
        return local_check.uninstall(args.target, errors.FactoryError, log)
    return local_check.install(args.target, paths.own_command(), errors.FactoryError, log)


def cmd_doctor(args, log=print):
    """Say what is missing or wrong in an installed repository; exit 1 when something must be fixed."""
    from soc_factory.diagnostics import doctor

    return doctor.run(args, log)


def add_install_arguments(install, asked=False):
    """Arguments shared by `install` and `init`; with `asked`, those left out stay unset, to be asked for."""
    install.add_argument(
        "--harness",
        "--tool",
        dest="tool",
        required=not asked,
        choices=harnesses.TOOLS,
        help="coding agent to write the adapter for",
    )
    install.add_argument("--target", help=TARGET_HELP)
    install.add_argument(
        "--factory-repo",
        help="OWNER/NAME of the repository holding the CI actions (default: origin of this checkout)",
    )
    install.add_argument(
        "--sha", help="full commit SHA of the factory repository to pin (default: HEAD of this checkout)"
    )
    install.add_argument("--no-ci", action="store_true", help="skip the guardrails workflow")
    install.add_argument(
        "--with-codeowners",
        metavar="ORG",
        help="also write .github/CODEOWNERS with teams under ORG (teams must exist)",
    )
    install.add_argument(
        "--codeowner",
        metavar="@OWNER",
        help="also write .github/CODEOWNERS with one owner (@user or @org/team) for every rule",
    )
    install.add_argument(
        "--profile",
        choices=sorted(profiles.PROFILES),
        help="language profile: uniform linter config and commands",
    )
    install.add_argument(
        "--scaffold",
        metavar="PACKAGE",
        help="with --profile: also create the directory layout (new repositories)",
    )
    install.add_argument("--python-target", default="py311", help="Python target for the python profile")
    actions = install.add_mutually_exclusive_group()
    actions.add_argument(
        "--vendor",
        action="store_true",
        help="copy the CI actions and scripts into the target (the default)",
    )
    actions.add_argument(
        "--pinned-actions",
        action="store_true",
        help="call the factory's actions pinned to a commit instead of copying them",
    )
    install.add_argument(
        "--level",
        choices=options.LEVELS,
        default=None if asked else "standard",
        help="starter = secrets, Unicode, trailers and the tests if any; standard = everything (default)",
    )
    install.add_argument("--without", action="append", metavar="NAME", help=WITHOUT_HELP)
    install.add_argument("--no-tests", action="store_true", help=NO_TESTS_HELP)
    install.add_argument("--dry-run", action="store_true")


def version_line():
    """What `--version` prints: the version and the commit the files come from."""
    return "soc-factory %s (source %s)" % (paths.read_source("VERSION").strip(), git.source_ref())


def build_parser():
    """The `soc-factory` command line: one subcommand per action, each bound to its function."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=version_line())
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install", help="install assets into a target repository")
    add_install_arguments(install)
    install.set_defaults(func=installer.cmd_install)

    update = sub.add_parser("update", help="re-render with the locked parameters")
    update.add_argument("--target", help=TARGET_HELP)
    update.add_argument("--factory-repo")
    update.add_argument("--sha", help="new full commit SHA to pin")
    update.add_argument("--dry-run", action="store_true")
    update.add_argument(
        "--allow-downgrade", action="store_true", help="write over files installed by a newer factory"
    )
    update.add_argument("--restore", action="store_true", help="recreate installed files that were deleted")
    update.add_argument("--without", action="append", metavar="NAME", help=WITHOUT_HELP)
    update.add_argument("--no-tests", action="store_true", help=NO_TESTS_HELP)
    update.add_argument(
        "--keep",
        action="append",
        metavar="PATH",
        help="keep your version of this file: no conflict until the factory's version changes (repeatable)",
    )
    update.set_defaults(func=installer.cmd_update)

    upgrade = sub.add_parser("upgrade", help="reinstall this command at a newer commit of the factory")
    upgrade.add_argument("--to", help="full commit SHA (default: head of the factory's default branch)")
    upgrade.add_argument("--dry-run", action="store_true")
    upgrade.set_defaults(func=installer.cmd_upgrade)

    verify = sub.add_parser("verify", help="report missing or locally modified files")
    verify.add_argument("--target", help=TARGET_HELP)
    verify.set_defaults(func=installer.cmd_verify)

    init_parser = sub.add_parser(
        "init", help="install, optionally commit and open the pull request, say what is next"
    )
    add_install_arguments(init_parser, asked=True)
    init_parser.add_argument(
        "--commit", action="store_true", help="commit the installed files on a new branch"
    )
    init_parser.add_argument(
        "--push", action="store_true", help="push the branch and open a pull request (implies --commit)"
    )
    init_parser.add_argument(
        "--assisted",
        metavar="TOOL/Dn",
        help="Factory-Assisted trailer of the commits, required with --commit and --push: "
        "`none` if no agent helped, else e.g. codex/D2",
    )
    init_parser.add_argument(
        "--branch", default="chore/install-factory", help="branch name (default: %(default)s)"
    )
    init_parser.set_defaults(func=init.cmd_init)

    sync_cmd = sub.add_parser(
        "sync", help="say the next step to bring a repository up to date; changes nothing"
    )
    sync_cmd.add_argument("--target", help=TARGET_HELP)
    sync_cmd.set_defaults(func=cmd_sync)

    check = sub.add_parser("check", help="run the fast checks on what is staged, before a commit")
    check.add_argument("--staged", action="store_true", help="secrets and invisible Unicode in the index")
    check.add_argument("--target", help=TARGET_HELP)
    check.set_defaults(func=cmd_check)

    hook = sub.add_parser("hook", help="install or remove the optional git pre-commit hook of this clone")
    hook.add_argument("action", choices=("install", "uninstall"))
    hook.add_argument("--target", help=TARGET_HELP)
    hook.set_defaults(func=cmd_hook)

    doctor = sub.add_parser("doctor", help="say what is missing in an installed repository")
    doctor.add_argument("--target", help=TARGET_HELP)
    online = doctor.add_mutually_exclusive_group()
    online.add_argument(
        "--repo", help="OWNER/NAME on GitHub whose ruleset to check (default: from origin, on github.com)"
    )
    online.add_argument(
        "--offline", action="store_true", help="do not call GitHub: the ruleset is not checked"
    )
    doctor.set_defaults(func=cmd_doctor)

    setup = sub.add_parser("github-setup", help="check or apply the GitHub ruleset of a repository")
    setup.add_argument(
        "--repo", help="OWNER/NAME of the code repository (default: from origin, on github.com)"
    )
    setup.add_argument(
        "--apply",
        action="store_true",
        help="create the ruleset, or add to and tighten it (default: check only)",
    )
    setup.set_defaults(func=github.cmd_github_setup)
    return parser


def main(argv=None):
    """Run the command line; a FactoryError is printed as one line and gives exit code 1."""
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except errors.FactoryError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
