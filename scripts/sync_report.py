"""`soc-factory sync`, first slice (ADR 0005): say what the next step is, and change nothing.

The repository's files are read from the default branch of its remote, in a temporary copy, so that neither
the working copy nor the repository's git settings take part. `factory` is the installer module calling this
one.

Exit codes: 0 nothing to do, 1 a step is left, 2 something could not be checked.
"""

import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

UPDATE_BRANCH = "chore/update-factory"  # fixed: how an update pull request is found again
# the `languages:` line of the CodeQL step: the value is the repository's to choose
LANGUAGES_RE = re.compile(r"languages:\s*[A-Za-z, -]+?(\s+#.*)?")
NO_RULESET = "Upgrade to GitHub Pro"  # GitHub's answer on a private repository of a free account


class NotChecked(Exception):
    """Something `sync` needs could not be read."""


def git(cwd, *args, ok=(0,)):
    """(exit code, output) of git in `cwd`, without the caller's repository variables or a prompt."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https:ssh:file:git")
    try:
        proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise NotChecked("git could not start (%s)" % exc.strerror) from None
    if proc.returncode not in ok:
        raise NotChecked("git %s failed" % args[0])
    return proc.returncode, proc.stdout.strip()


def command_origin(factory):
    """(where the factory's history is, commit of this command, whether `upgrade` can replace it)."""
    if not factory.paths.PACKAGED:
        return str(factory.paths.ROOT), factory.source_ref(), False
    url, commit = factory.install_record()
    return url, commit or factory.source_ref(), bool(commit)


class History:
    """The factory's commits, fetched once into a temporary folder."""

    def __init__(self, factory, url, folder):
        self.factory, self.url, self.folder, self.cloned = factory, url, folder, False

    def path(self):
        """The bare clone of the factory, made on first use."""
        if not self.cloned:
            if not self.url:
                raise NotChecked("where this command comes from is not recorded")
            git(self.folder.parent, "clone", "-q", "--bare", "--", self.url, str(self.folder))
            self.cloned = True
        return self.folder

    def head(self):
        """Commit of the factory's default branch."""
        head = git(self.path(), "rev-parse", "HEAD")[1]
        if not self.factory.SHA_RE.fullmatch(head):
            raise NotChecked("the default branch of the factory could not be read")
        return head

    def descends(self, newer, older):
        """True when `older` is in the history of `newer`."""
        if newer == older:
            return True
        if not all(self.factory.SHA_RE.fullmatch(c or "") for c in (newer, older)):
            raise NotChecked("a commit of the command or of the install is not recorded")
        code = git(self.path(), "merge-base", "--is-ancestor", older, newer, ok=(0, 1, 128))[0]
        return code == 0


def check_upgrade(factory, history, commit, upgradable, log):
    """(a step is left, something was not checked) for the installed command."""
    if not upgradable:
        log("upgrade: not checked (not installed from git: update this command the way you installed it)")
        return False, True
    try:
        head = history.head()
        if head == commit:
            log("upgrade: nothing, this command is at %s" % commit[:12])
            return False, False
        if not history.descends(head, commit):
            log("upgrade: not offered, this command (%s) is not in the history of the factory" % commit[:12])
            return False, True
    except NotChecked as exc:
        log("upgrade: not checked (%s)" % exc)
        return False, True
    log("upgrade: the factory moved from %s to %s" % (commit[:12], head[:12]))
    log("next: upgrade -> %s upgrade --to %s" % (factory.cli(), head))
    return True, False


def switch_off(text, name, shipped):
    """The workflow with its `name` step commented out again: the reverse of `enable_step`."""
    languages = re.search(r"#\s+(languages:.*)", shipped)
    out, column = [], None
    for line in text.split("\n"):
        body = line.lstrip()
        indent = len(line) - len(body)
        if body.startswith("- uses:") and re.search(r"/%s(@|$)" % name, body):
            column = indent
        elif column is not None and (not body or indent <= column):
            column = None
        if column is not None:
            if name == "sast" and languages and LANGUAGES_RE.fullmatch(body):  # as `doctor` accepts it
                line = line[:indent] + languages.group(1)  # the value is the repository's to choose
            line = line[:column] + "# " + line[column:]
        out.append(line)
    return "\n".join(out)


def only_documented_changes(factory, path, shipped, installed):
    """True when the workflow is the installed one with only what the factory documents as allowed.

    That is `deps` or `sast` switched on, and trailers made optional.
    """
    if not path.is_file() or path.is_symlink():
        return False
    variants = [path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")]
    for name in ("deps", "sast"):
        variants += [switch_off(text, name, shipped) for text in variants]
    variants += [text.replace('require: "false"', 'require: "true"') for text in variants]
    return any(factory.digest(text) == installed for text in variants[1:])


def github_setup_command(factory, repo, apply=False):
    """The `github-setup` to run; it must reach github.com even when GH_HOST names another host."""
    host_is_other = os.environ.get("GH_HOST") not in (None, "", "github.com")
    prefix = "GH_HOST=github.com " if host_is_other else ""
    return "%s%s github-setup --repo %s%s" % (prefix, factory.cli(), repo, " --apply" if apply else "")


def check_files(factory, clone, lock, commit, repo, target, log):
    """ "same", "step" or "unknown" for the files of the default branch."""
    params = dict(lock["params"])
    if not params.get("vendor") and not params.get("no_ci"):
        ours = factory.default_factory_repo()
        if not ours or ours.lower() != str(params.get("factory_repo")).lower():
            log("files: not checked (the workflow calls another repository than this command comes from)")
            return "unknown"
        params["sha"] = commit
    shipped = factory.render(params)
    locked = lock["files"]
    update = update_command(factory, lock, commit, target)

    # as `doctor` does: a lock claiming "no CI" must not hide the guardrail files from the comparison
    guards = (factory.WORKFLOW_PATH, ".github/factory")
    # a real --no-ci install lists none
    listed = any(factory.is_check_file(r) and r.startswith(".github/") for r in lock["files"])
    if params.get("no_ci") and (listed or any(os.path.lexists(clone / n) for n in guards)):
        log(
            "files: %s says no CI, but guardrail files are listed or present: review the lock file"
            % factory.LOCK_PATH
        )
        return "step"

    left = [r for r in sorted(set(shipped) | set(locked)) if os.path.lexists(clone / (r + ".factory-new"))]
    if left:
        names = ", ".join(factory.clean(r + ".factory-new") for r in left)
        log("files: unresolved conflicts, merge each by hand then delete it: %s" % names)
        return "step"
    # every locked file, as `doctor` does: a changed parameter must not hide one that is gone
    deleted = [
        r
        for r in sorted(locked)  # a retired asset that is gone is only forgotten by `update`
        if not (clone / r).is_file() and (r in shipped or not factory.is_asset(r))
    ]
    if deleted:
        log("files: deleted since install: %s" % ", ".join(factory.clean(r) for r in deleted))
        if all(r in shipped for r in deleted):
            log("       recreate them: %s --restore, in a pull request" % update)
        else:
            log("       restore them from git history, or review %s" % factory.LOCK_PATH)
        return "step"
    workflow = factory.WORKFLOW_PATH
    documented = (
        workflow in shipped
        and workflow in locked
        and only_documented_changes(factory, clone / workflow, shipped[workflow], locked[workflow])
    )
    edited = [
        rel
        for rel, text in sorted(shipped.items())
        if factory.is_check_file(rel)
        and rel in locked
        and factory.check_file_state(clone / rel, rel, text) == "different"
        and factory.file_digest(clone / rel) != locked[rel]
        and not (rel == workflow and documented)
    ]
    if edited:
        log("files: checks were edited: %s" % ", ".join(factory.clean(r) for r in edited))
        log("       undo the edit, or delete the file and run %s --restore, in a pull request" % update)
        return "step"

    if factory.CLAUDE_GUARD in locked and factory.CLAUDE_GUARD in shipped:
        if not factory.guard_registered(clone):
            log("files: %s: %s" % factory.guard_missing_message())
            return "step"
        unseen = factory.guard_unseen(clone)
        if unseen:  # a warning: nothing to stop on
            log("files: %s: %s" % factory.guard_unseen_message(unseen))

    if params.get("tool") == "copilot":
        off = factory.hooks_switched_off(clone)
        for problem, fix in off:
            log("files: %s: %s" % (problem, fix))
        if off:
            return "step"

    settings = factory.CLAUDE_SETTINGS
    # an untouched file is left to `update`, advised below
    if (
        settings in locked
        and settings in shipped
        and factory.file_digest(clone / settings) != locked[settings]
    ):
        gaps = factory.settings_gaps(clone, shipped[factory.CLAUDE_SETTINGS])
        if gaps:
            log("files: %s: %s" % factory.settings_gaps_message(gaps))
            return "step"

    # an older workflow with optional trailers no longer compares as such with the shipped one
    relaxed = documented and 'require: "false"' in (clone / workflow).read_text("utf-8", "replace")
    if relaxed or (
        workflow in shipped
        and factory.check_file_state(clone / workflow, workflow, shipped[workflow]) == "optional-trailers"
    ):
        log("warning: the workflow does not require trailers on every commit (rule 8)")
    lines = []
    factory.sync(clone, shipped, locked, True, lines.append)
    factory.retire(clone, shipped, dict(locked), True, lines.append)  # what `update` would remove
    changes = [line for line in lines if not line.startswith("ok ")]
    if not changes:
        log("files: up to date on the default branch")
        return "same"
    for line in changes:
        log("files: %s" % factory.clean(line))
    if documented and any(line.startswith("conflict %s " % workflow) for line in changes):
        keep = "%s update --keep %s --target %s" % (factory.cli(), workflow, shlex.quote(str(target)))
        log("       the workflow has settings of your own: after the update, merge %s.factory-new" % workflow)
        log("       into it by hand, delete that file, then run %s" % keep)
    try:
        with factory.github_com(True):  # the repository is on github.com, whatever GH_HOST says
            pulls = factory.gh_api(
                ["repos/%s/pulls?state=open&head=%s:%s" % (repo, repo.split("/")[0], UPDATE_BRANCH)]
            )
    except (factory.FactoryError, OSError, ValueError) as exc:
        log("could not look for an update pull request (%s)" % factory.clean(exc))
        log("check for an open update pull request before you update")
        pulls = None
    if pulls:
        log("the update pull request is open: %s" % factory.clean(pulls[0].get("html_url")))
        log("next: merge it, then run `sync` again")
    elif (
        git(clone, "rev-parse", "-q", "--verify", "origin/%s" % UPDATE_BRANCH, ok=(0, 1))[0] == 0
        and git(clone, "merge-base", "--is-ancestor", "origin/%s" % UPDATE_BRANCH, "HEAD", ok=(0, 1))[0]
    ):
        log("next: the branch %s holds unmerged work and has no open pull request: check it" % UPDATE_BRANCH)
    else:
        log("next: update -> %s, on a branch named %s, then a pull request" % (update, UPDATE_BRANCH))
    return "step"


def check_ruleset(factory, repo, log):
    """ "same", "step" or "unknown" for the ruleset of the repository."""
    wanted = json.loads(factory.read_source(factory.RULESET_PATH))
    apply = github_setup_command(factory, repo, apply=True)
    try:
        with factory.github_com(True):
            item = next((r for r in factory.list_rulesets(repo) if r.get("name") == wanted["name"]), None)
            actual = item and factory.gh_api(["repos/%s/rulesets/%s" % (repo, item["id"])])
    except factory.FactoryError as exc:
        if NO_RULESET in str(exc):
            log("ruleset: not protected, GitHub offers no ruleset on this repository (plan or visibility)")
            return "step"
        log("ruleset: not checked (%s)" % factory.clean(exc))
        return "unknown"
    if actual is None:
        log("ruleset: missing")
        log("next: github-setup -> %s" % apply)
        return "step"
    if actual.get("target") not in (None, wanted["target"]):
        target = factory.clean(actual["target"])
        log("ruleset: %s protects a %s, not a %s" % (wanted["name"], target, wanted["target"]))
        log("next: rename it in the repository rules, then run `sync` again")
        return "step"
    problems = factory.ruleset_drift(wanted, actual)  # only what `github-setup` would add or tighten
    if not problems:
        log("ruleset: has what the factory wants")
        return "same"
    for line in problems:
        log("ruleset: %s" % factory.clean(line))
    if problems == [factory.HIDDEN_BYPASS]:
        log("ruleset: the rest matches, but the bypass list was not checked")
        return "unknown"
    if factory.HIDDEN_BYPASS in problems:  # `github-setup` writes nothing without the list
        log("next: ask an administrator of the repository to run `%s`" % apply)
    else:
        log("next: github-setup -> %s" % apply)
    return "step"


def host(url):
    """Host of a git URL, exactly: `evilgithub.com` is not `github.com`."""
    if "://" in url:
        return (urlsplit(url).hostname or "").lower()
    return url.split(":", 1)[0].split("@")[-1].lower()


def origin_url(target):
    """The configured URL of `origin`, read as text: nothing the repository names is run."""
    code, url = git(target, "config", "--get", "remote.origin.url", ok=(0, 1))
    if code or not url or url.startswith("-"):
        raise NotChecked("the repository has no remote named origin")
    local = Path(target) / url
    return str(local) if "://" not in url and ":" not in url and local.exists() else url


def update_command(factory, lock, commit, target):
    """The `update` to run; a pinned install must be told the new commit, or it keeps the old actions."""
    command = "%s update --target %s" % (factory.cli(), shlex.quote(str(target)))
    params = lock["params"] if lock else {}
    if params and not params.get("vendor") and not params.get("no_ci"):
        command += " --sha %s" % commit
    return command


def github_repository(factory, target):
    """OWNER/NAME of `origin` when it is exactly on github.com, else None."""
    configured = git(target, "config", "--get", "remote.origin.url")[1]
    match = factory.REMOTE_RE.search(configured) if host(configured) == "github.com" else None
    repo = "%s/%s" % match.groups() if match else None
    return repo if repo and factory.REPO_RE.fullmatch(repo) else None


def manual(factory, lock, commit, repo, target, log):
    """The commands to run by hand when `sync` cannot tell which way is forward."""
    log("       check by hand: %s doctor --target %s" % (factory.cli(), shlex.quote(str(target))))
    update = update_command(factory, lock, commit, target)
    setup = ", and %s" % github_setup_command(factory, repo) if repo else ""
    log("       then, if this command is the newer one: %s%s" % (update, setup))


def report(factory, args, log=print):
    """Say the next step for --target; see the exit codes above."""
    target = factory.target_dir(args.target)
    if not (target / ".git").exists():
        raise factory.FactoryError("`sync` needs a git repository with a remote")
    history_url, commit, upgradable = command_origin(factory)
    with tempfile.TemporaryDirectory() as tmp:
        history = History(factory, history_url, Path(tmp) / "factory")
        step, unknown = check_upgrade(factory, history, commit, upgradable, log)
        if step:
            return 1  # what the files and the ruleset should be depends on the new command
        try:
            url = origin_url(target)
            clone = Path(tmp) / "code"
            git(tmp, "clone", "-q", "--no-tags", "--", url, str(clone))
            lock = factory.load_lock(clone)
            if lock is None:
                log("files: the factory is not on the default branch")
                log("next: merge the pull request that installs it, or run `%s init`" % factory.cli())
                return 1
            repo = github_repository(factory, target)
            ours = factory.version_key(factory.read_source("VERSION").strip())
            if factory.version_key(lock["factory_version"]) > ours:
                log("files: not checked, the repository records a newer factory version than this command")
                manual(factory, lock, commit, repo, target, log)
                return 2
            try:
                known = history.descends(commit, lock["source_ref"])
                why = "the repository was installed by a newer command, or from another history"
            except NotChecked as exc:
                known, why = False, str(exc)
            if not known:
                log("files: not checked, %s" % why)
                manual(factory, lock, commit, repo, target, log)
                return 2
            if not repo:
                raise NotChecked("origin is not a GitHub repository")
            files = check_files(factory, clone, lock, commit, repo, target, log)
            if files == "step":
                return 1
        except (
            NotChecked,
            factory.FactoryError,
            OSError,
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
            ArithmeticError,
        ) as exc:
            log("files: not checked (%s)" % factory.clean(exc))
            return 2
        level, no_ci = lock["params"].get("level", "standard"), lock["params"].get("no_ci")
        if level == "starter" or no_ci:
            log("ruleset: skipped (%s)" % ("installed with --no-ci" if no_ci else "starter level"))
            ruleset = "same"
        else:
            try:
                ruleset = check_ruleset(factory, repo, log)
            except (factory.FactoryError, OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
                log("ruleset: not checked (%s)" % factory.clean(exc))
                ruleset = "unknown"
    if ruleset == "step":
        return 1
    if unknown or "unknown" in (files, ruleset):
        log("nothing else was found, but not everything could be checked")
        return 2
    log("nothing to do")
    return 0
