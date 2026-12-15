"""init: the first install in a new repository, its questions, and its first commit."""

import re
import shlex
import subprocess

from soc_factory import errors, harnesses, installer, lockfile, options, paths, profiles
from soc_factory.integrations import git

ASSISTED_RE = re.compile(r"(none|[a-z][a-z0-9-]*/D[0-2])")


def init_trailers(assisted):
    """Trailer paragraphs of the commits made by init: unassisted or the agent and its level, always C3.

    The install touches /.github/ and /.factory/, which the factory's policy puts at C3 for every commit.
    """
    if not ASSISTED_RE.fullmatch(assisted):
        raise errors.FactoryError("--assisted must be `none` or <tool>/D0..D2 (installing guardrails is C3)")
    return ["Factory-Assisted: %s" % assisted, "Change-Class: C3"]


def init_preflight(args, target):
    """Refuse before any file is written when the commit or push cannot succeed."""
    if not (target / ".git").exists():
        raise errors.FactoryError("--commit needs a git repository in the target (run `git init`)")
    if args.branch.startswith("-"):
        raise errors.FactoryError("invalid branch name %r" % args.branch)
    git.git(target, "check-ref-format", "--branch", args.branch)
    if git.git(target, "diff", "--cached", "--name-only"):
        raise errors.FactoryError("the index holds staged changes: commit or unstage them first")
    try:
        git.git(target, "rev-parse", "--verify", "refs/heads/%s" % args.branch)
    except errors.FactoryError:
        pass
    else:
        raise errors.FactoryError("branch %s already exists" % args.branch)
    if args.push:
        try:
            git.git(target, "remote", "get-url", "origin")
        except errors.FactoryError:
            raise errors.FactoryError("--push needs a remote named origin") from None


def print_commit_steps(args, target, message, log):
    """Print the commands that commit the installed files; return (base branch, whether it must be pushed)."""
    quoted = shlex.quote(args.target)
    has_git = (target / ".git").exists()
    try:
        git.git(target, "rev-parse", "--verify", "HEAD")
        base, empty = git.git(target, "rev-parse", "--abbrev-ref", "HEAD"), False
    except errors.FactoryError:
        base, empty = "main", True
    log("review the files, then commit them on a branch:")
    if empty:  # without a base commit, the install would land on the default branch unreviewed
        if not has_git:
            log("     git -C %s init" % quoted)
        log("     git -C %s symbolic-ref HEAD refs/heads/main" % quoted)
        log(
            "     git -C %s commit --allow-empty -m %s -m %s"
            % (quoted, shlex.quote("chore: initial commit"), shlex.quote(message[-1]))
        )
    staged = [lockfile.LOCK_PATH, *sorted(lockfile.load_lock(target)["files"])]
    log("     git -C %s checkout -b %s" % (quoted, shlex.quote(args.branch)))
    log("     git -C %s add -- %s" % (quoted, " ".join(shlex.quote(p) for p in staged)))
    log("     git -C %s commit %s" % (quoted, " ".join(shlex.quote(part) for part in message)))
    return base, empty


def ask_options(args):
    """Ask for the install options that were not given; True when something was asked."""
    asked = False
    if not args.tool:
        args.tool = options.ask(
            "Coding agent (%s): " % ", ".join(harnesses.TOOLS), lambda a: a in harnesses.TOOLS
        )
        asked = True
    if not args.codeowner and not args.with_codeowners:
        question = "Code owner of the protected files (@user or @org/team, empty for none): "
        args.codeowner = options.ask(question, lambda a: not a or options.OWNER_RE.fullmatch(a)) or None
        asked = True
    if args.level is None and args.profile is None:
        question = "Use the recommended settings (standard level, no language profile)? [Y/n] "
        if options.ask(question, lambda a: a.lower() in ("", "y", "yes", "n", "no")).lower().startswith("n"):
            args.level = options.ask(
                "Level (%s): " % ", ".join(options.LEVELS), lambda a: a in options.LEVELS
            )
            if args.level == "standard":
                question = "Language profile (%s, empty for none): " % ", ".join(sorted(profiles.PROFILES))
                args.profile = options.ask(question, lambda a: not a or a in profiles.PROFILES) or None
        asked = True
    return asked


def cmd_init(args, log=print):
    """Install, then optionally commit on a branch (--commit) and push it with a pull request (--push).

    Raises FactoryError, before writing anything, when the target is not a clean git repository, the branch
    name is invalid or taken, or --push has no origin. In an empty repository, an initial commit creates
    `main` first, and --push publishes that `main` too (else the first branch pushed becomes the default).
    """
    if args.assisted is not None:
        trailers = init_trailers(args.assisted)
    elif args.commit or args.push:
        raise errors.FactoryError(
            "--assisted is required with --commit and --push: `none` if no agent helped, else <tool>/D0..D2"
        )
    else:  # printed commands only: a placeholder the trailer check rejects until it is filled in
        trailers = ["Factory-Assisted: TOOL/Dn"]
    target = git.target_dir(args.target)
    if args.target is None:
        log("target: %s" % errors.clean(target))
        args.target = str(target)  # the printed commands must work from any folder
    asked = False
    if options.interactive():
        if lockfile.load_lock(target) is not None:  # say so before asking anything
            raise errors.FactoryError("already installed here: use `update`")
        asked = ask_options(args)
    if not args.tool:
        from soc_factory import cli  # here: cli imports this module

        cli.build_parser().error("the following arguments are required: --harness/--tool")
    args.level = args.level or "standard"
    commit = (args.commit or args.push) and not args.dry_run
    if commit:
        init_preflight(args, target)
    if asked and not args.dry_run:
        args.dry_run = True
        installer.cmd_install(args, log)
        args.dry_run = False
        if options.ask("Install these files? [y/N] ", lambda a: True).lower() not in ("y", "yes"):
            log("nothing was written")
            return 1
    rc = installer.cmd_install(args, log)
    if args.dry_run or rc != 0:
        if rc == 2:
            log("conflicts: merge each .factory-new file by hand and delete it, then run")
            log("  %s update --target %s --keep <file>" % (paths.cli(), shlex.quote(args.target)))
            log("for each, and commit. For the workflow and copied checks, take the factory's version")
        return rc
    remote, has_origin = None, False
    if (target / ".git").exists():
        try:
            url = git.git(target, "remote", "get-url", "origin")
            has_origin = True  # even when the URL is not a github.com one (SSH alias, GitHub Enterprise)
            match = git.REMOTE_RE.search(url)
            remote = "%s/%s" % match.groups() if match else None
        except errors.FactoryError:
            pass
    repo = remote or "OWNER/NAME"
    # one paragraph for all trailers: git only reads the last one as trailers
    message = ["-m", "chore: install factory guardrails", "-m", "\n".join(trailers)]
    if commit:
        created_base = False
        try:
            git.git(target, "rev-parse", "--verify", "HEAD")
        except errors.FactoryError:
            git.git(target, "symbolic-ref", "HEAD", "refs/heads/main")
            git.git(
                target,
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "chore: initial commit",
                *message[2:],
            )
            created_base = True
        base = git.git(target, "rev-parse", "--abbrev-ref", "HEAD")
        git.git(target, "checkout", "-q", "-b", args.branch)
        lock = lockfile.load_lock(target)
        staged = [lockfile.LOCK_PATH, *sorted(lock["files"])]
        git.git(target, "add", "--", *staged)
        git.git(target, "commit", "-q", *message, "--", *staged)
        push_base = created_base
        log("committed on branch %s (base %s)" % (args.branch, base))
        if args.push:
            # an empty GitHub repository takes the first branch pushed as its default branch
            if created_base or not git.git(target, "ls-remote", "--heads", "origin"):
                log("pushing %s too: the GitHub repository was empty" % base)
                git.git(target, "push", "-q", "origin", base)
            git.git(target, "push", "-q", "-u", "origin", args.branch)
            try:
                proc = subprocess.run(
                    ["gh", "pr", "create", "--fill", "--base", base, "--head", args.branch],
                    cwd=str(target),
                    capture_output=True,
                    text=True,
                )
            except FileNotFoundError:
                raise errors.FactoryError(
                    "branch pushed, but gh is not installed: open the pull request on GitHub"
                ) from None
            if proc.returncode != 0:
                raise errors.FactoryError(
                    "branch pushed, but gh pr create failed: %s" % errors.clean(proc.stderr.strip())
                )
            log(proc.stdout.strip())
    else:
        base, push_base = print_commit_steps(args, target, message, log)
        if args.assisted is None:
            log("     replace TOOL/Dn with none, or with your agent and level (codex/D2); in both cases add,")
            log("     on the next line of the same -m, Change-Class: C3")
    log("next:")
    if not args.push:
        quoted = shlex.quote(args.target)
        log("  0. push and open the pull request:")
        if not has_origin:
            log("     git -C %s remote add origin https://github.com/%s.git" % (quoted, repo))
        if push_base:  # first, or the install branch would become the default branch on GitHub
            log("     git -C %s push -u origin %s" % (quoted, shlex.quote(base)))
        else:
            log("     only if the GitHub repository is still empty, push %s first:" % base)
            log("       git -C %s push -u origin %s" % (quoted, shlex.quote(base)))
        log("     git -C %s push -u origin %s" % (quoted, shlex.quote(args.branch)))
        log(
            "     (cd %s && gh pr create --fill --base %s --head %s)"
            % (quoted, shlex.quote(base), shlex.quote(args.branch))
        )
    log("  1. get the pull request reviewed and merged (the guardrails check must be green)")
    lock_params = lockfile.load_lock(target)["params"]
    owned = lock_params.get("codeowner") or lock_params.get("codeowners_org")
    if lock_params.get("vendor") and not owned:
        log("     the checks are copied under .github/: without CODEOWNERS and the ruleset, a pull request")
        log("     can edit them and pass (add --codeowner @you-or-team when installing)")
    if args.level == "starter":
        log(
            "  2. the starter level needs no ruleset. To enforce the checks later, delete .factory/lock.json,"
        )
        log("     then install at the standard level and merge the .factory-new files (the workflow too)")
        log("  3. see what is missing:")
        log("     %s doctor --target %s" % (paths.cli(), shlex.quote(args.target)))
    else:
        log("  2. create the ruleset that blocks merging:")
        log("     %s github-setup --repo %s --apply" % (paths.cli(), repo))
        log("  3. see what is missing:")
        log("     %s doctor --target %s --repo %s" % (paths.cli(), shlex.quote(args.target), repo))
    if args.tool in harnesses.SKILL_DIRS and "soc-factory" not in lock_params.get("without", []):
        start = "$soc-factory" if args.tool == "codex" else "/soc-factory"
        log("or open %s in the repository and run %s setup" % (args.tool, start))
    return 0
