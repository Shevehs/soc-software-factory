"""The parameters of an install: checking them, reading them from the command line, asking for them."""

import re
import subprocess
import sys

from soc_factory import errors, harnesses, paths, profiles
from soc_factory.integrations import git

SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # SHA-1 or SHA-256 object ids
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ORG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
OWNER_RE = re.compile(r"^@[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$")
LEVELS = ("standard", "starter")


def validate(params):
    """Refuse install parameters the factory cannot honour (tool, level, profile, options)."""
    check_without_type(params.get("without") or [])
    if params["tool"] not in harnesses.TOOLS:
        raise errors.FactoryError(
            "unknown tool %r (choose from %s)" % (params["tool"], ", ".join(harnesses.TOOLS))
        )
    if params.get("level", "standard") not in LEVELS:
        raise errors.FactoryError("--level must be one of %s" % ", ".join(LEVELS))
    if params.get("level") == "starter" and params.get("profile"):
        raise errors.FactoryError("--level starter does not use a language profile")
    if params.get("vendor") and params.get("no_ci"):
        raise errors.FactoryError("--vendor copies the CI actions: it cannot be combined with --no-ci")
    if not params.get("no_ci") and not params.get("vendor"):
        if (
            not params.get("factory_repo")
            or not REPO_RE.fullmatch(params["factory_repo"])
            or ".." in params["factory_repo"].split("/")
        ):
            raise errors.FactoryError("--factory-repo OWNER/NAME is required (or pass --no-ci)")
        if not params.get("sha") or not SHA_RE.fullmatch(params["sha"]):
            raise errors.FactoryError("--sha must be a full commit SHA (40 or 64 hex), never a branch or tag")
    profile = params.get("profile")
    if profile and profile not in profiles.PROFILES:
        raise errors.FactoryError(
            "unknown profile %r (choose from %s)" % (profile, ", ".join(profiles.PROFILES))
        )
    if params.get("scaffold"):
        if not profile:
            raise errors.FactoryError("--scaffold needs --profile")
        if not profiles.PACKAGE_RE.fullmatch(params["scaffold"]):
            raise errors.FactoryError(
                "--scaffold must be a Python package name (lowercase letters, digits, _)"
            )
    if params.get("test_python") and not profiles.PYTHON_RE.fullmatch(str(params["test_python"])):
        raise errors.FactoryError("`test_python` in the lock file must be a Python version such as 3.11")
    if profile and not profiles.TARGET_RE.fullmatch(params.get("python_target") or "py311"):
        raise errors.FactoryError("--python-target must look like py311")
    if params.get("codeowners_org") and not ORG_RE.fullmatch(params["codeowners_org"]):
        raise errors.FactoryError("invalid --with-codeowners organisation name")
    if params.get("codeowner") and not OWNER_RE.fullmatch(params["codeowner"]):
        raise errors.FactoryError("--codeowner must look like @user or @org/team")
    if params.get("codeowner") and params.get("codeowners_org"):
        raise errors.FactoryError("--codeowner and --with-codeowners are mutually exclusive")


def check_without(names):
    """Refuse a --without name that is not one of the factory's skills or sub-agents."""
    unknown = sorted(set(names) - set(harnesses.asset_names()))
    if unknown:
        raise errors.FactoryError(
            "--without %s: not a skill or sub-agent of the factory (choose from %s)"
            % (errors.clean(", ".join(unknown)), ", ".join(harnesses.asset_names()))
        )


def check_without_type(names):
    """Refuse a `without` value of the lock file that is not a list of names."""
    if not isinstance(names, (list, tuple)) or not all(isinstance(name, str) for name in names):
        raise errors.FactoryError("`without` in the lock file must be a list of names")


def checkout_warnings(params):
    """Warnings when the pinned SHA does not describe the checkout the files come from."""
    warnings = []
    ref = git.source_ref()
    if params.get("sha") and ref != "unknown" and params["sha"] != ref:
        warnings.append(
            "warning: --sha differs from this checkout (%s): the files come from the "
            "checkout, the workflow pins your SHA" % ref
        )
    if paths.PACKAGED:
        return warnings
    if params.get("sha") and params["sha"] == ref:
        try:
            remote = subprocess.run(
                ["git", "-C", str(paths.ROOT), "branch", "-r", "--contains", ref],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            if not remote:
                warnings.append(
                    "warning: this commit is on no remote branch: push it, "
                    "or the target's CI cannot fetch the actions"
                )
        except (OSError, subprocess.CalledProcessError):
            pass
    try:
        dirty = subprocess.run(
            ["git", "-C", str(paths.ROOT), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if dirty:
            warnings.append("warning: the factory checkout has uncommitted changes")
    except (OSError, subprocess.CalledProcessError):
        pass
    return warnings


def params_from_args(args, target, log=print):
    """Parameters of an install. The checks are copied unless pinning (or no CI) is asked for."""
    factory_repo, sha = args.factory_repo, args.sha
    vendor = args.vendor or not (args.no_ci or args.pinned_actions or sha or factory_repo)
    if not args.no_ci and not vendor:
        if not factory_repo and (factory_repo := git.default_factory_repo()):
            log("using --factory-repo %s (where the factory comes from)" % factory_repo)
        if not sha and SHA_RE.fullmatch(git.source_ref()):
            sha = git.source_ref()
            log("using --sha %s (the commit of this factory)" % sha)
    if args.no_tests:
        tests = {"no_tests": True}
    elif not args.no_ci and (args.scaffold or profiles.has_tests(target)):
        tests = {"tests": True, "test_python": profiles.detect_python(target, args.python_target, log)}
    else:
        tests = {}
    return {
        **tests,
        "tool": args.tool,
        "factory_repo": factory_repo,
        "sha": sha,
        "no_ci": args.no_ci,
        "codeowners_org": args.with_codeowners,
        "codeowner": args.codeowner,
        "profile": args.profile,
        "scaffold": args.scaffold,
        "python_target": args.python_target,
        "vendor": vendor,
        "level": args.level,
        **without_params(getattr(args, "without", None)),
    }


def without_params(names, before=()):
    """The `without` parameter: the names opted out before and now; absent when there are none."""
    check_without_type(before)  # before merging: a string would be read letter by letter
    names = [harnesses.RENAMED.get(name, name) for name in names or []]
    check_without(names)
    every = sorted({harnesses.RENAMED.get(name, name) for name in before} | set(names))
    return {"without": every} if every else {}


def interactive():
    """True when a person can answer: a terminal, not CI or a command run by an agent."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask(question, valid):
    """The answer to `question`, asked again until `valid` accepts it."""
    while True:
        try:
            answer = input(question).strip()
        except (EOFError, KeyboardInterrupt):
            raise errors.FactoryError("cancelled: nothing was written") from None
        if valid(answer):
            return answer
