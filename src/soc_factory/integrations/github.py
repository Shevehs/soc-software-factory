"""GitHub: the API calls, the default branch's ruleset, and github-setup."""

import contextlib
import copy
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from soc_factory import errors, options, paths
from soc_factory.integrations import git

RULESET_PATH = "guardrails/github/rulesets/default-branch.json"


def gh_api(args, body=None):
    """Run `gh api` (JSON body on stdin when given) and return the parsed answer."""
    cmd = ["gh", "api"] + list(args) + (["--input", "-"] if body is not None else [])
    try:
        proc = subprocess.run(
            cmd, input=json.dumps(body) if body is not None else None, capture_output=True, text=True
        )
    except FileNotFoundError:
        raise errors.FactoryError("the GitHub CLI `gh` is not installed or not on PATH") from None
    if proc.returncode != 0:
        raise errors.FactoryError(
            "gh api %s failed: %s" % (" ".join(args), (proc.stderr or proc.stdout).strip())
        )
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def list_rulesets(repo):
    """Every ruleset of the repository: GitHub returns them one page at a time."""
    found, page = [], 1
    while True:
        batch = gh_api(["repos/%s/rulesets?per_page=100&page=%d" % (repo, page)]) or []
        if not isinstance(batch, list):
            raise errors.FactoryError("unexpected answer from GitHub for the rulesets of %s" % repo)
        found += batch
        if len(batch) < 100:
            return found
        page += 1


def covers(wanted, found):
    """True when `found` contains everything in `wanted` (extra keys and list items are fine)."""
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(k in found and covers(v, found[k]) for k, v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(found, list) and all(any(covers(w, f) for f in found) for w in wanted)
    return wanted == found


# GitHub leaves the list out for a caller without write access to the ruleset
HIDDEN_BYPASS = "bypass_actors: not visible to this account: check as an administrator of the repository"


# rule parameters for which True is the looser value
LOOSER_WHEN_TRUE = ("do_not_enforce_on_create",)


def stricter(key, have, want):
    """The stricter of a repository's value and the wanted one for the rule parameter `key`."""
    if key == "allowed_merge_methods":  # a list of what is allowed: fewer is stricter
        return [method for method in have or [] if method in want] or want
    if isinstance(want, bool):
        return bool(have and want) if key in LOOSER_WHEN_TRUE else bool(have or want)
    if isinstance(want, int):
        return max(have, want) if isinstance(have, int) else want
    if isinstance(want, list):  # requirements: keep every one, add the missing ones
        merged = list(have or [])
        for item in want:
            context = item.get("context") if isinstance(item, dict) else None
            at = next((i for i, m in enumerate(merged) if context and m.get("context") == context), None)
            if at is not None:
                merged[at] = {**merged[at], **item}
            elif not any(covers(item, m) for m in merged):
                merged.append(item)
        return merged
    return want


def merge_ruleset(wanted, actual):
    """The ruleset to write over `actual`: what `wanted` asks is added or tightened, nothing is loosened.

    Bypass actors and excluded branches that `wanted` does not list are removed: each is a hole in it.
    """
    if actual.get("target") not in (None, wanted["target"]):
        raise errors.FactoryError(
            "the ruleset %s protects a %s, not a %s: rename it, then run again"
            % (wanted["name"], errors.clean(actual["target"]), wanted["target"])
        )
    conditions = copy.deepcopy(actual.get("conditions") or {})
    ref = conditions.setdefault("ref_name", {})
    include = list(ref.get("include") or [])
    ref["include"] = include + [r for r in wanted["conditions"]["ref_name"]["include"] if r not in include]
    ref["exclude"] = [r for r in ref.get("exclude") or [] if r in wanted["conditions"]["ref_name"]["exclude"]]
    rules = copy.deepcopy(actual.get("rules") or [])
    by_type = {rule["type"]: rule for rule in rules}
    for rule in wanted["rules"]:
        found = by_type.get(rule["type"])
        if found is None:
            rules.append(copy.deepcopy(rule))
        elif rule.get("parameters"):
            parameters = found.setdefault("parameters", {})
            for key, value in rule["parameters"].items():
                parameters[key] = stricter(key, parameters[key], value) if key in parameters else value
    return {
        "name": wanted["name"],
        "target": wanted["target"],
        "enforcement": wanted["enforcement"],
        "conditions": conditions,
        "bypass_actors": [a for a in actual.get("bypass_actors") or [] if a in wanted["bypass_actors"]],
        "rules": rules,
    }


def ruleset_drift(wanted, actual):
    """What `merge_ruleset` would change in the ruleset on GitHub, as readable lines."""
    merged = merge_ruleset(wanted, actual)
    problems = []
    ref = (actual.get("conditions") or {}).get("ref_name") or {}
    conditions = dict(actual.get("conditions") or {})
    conditions["ref_name"] = {**ref, "include": ref.get("include") or [], "exclude": ref.get("exclude") or []}
    found = {
        "name": actual.get("name"),
        "target": actual.get("target"),
        "enforcement": actual.get("enforcement"),
        "conditions": conditions,
        "bypass_actors": actual.get("bypass_actors"),
    }
    for key, value in found.items():
        if key == "bypass_actors" and key not in actual:
            problems.append(HIDDEN_BYPASS)
        elif value != merged[key]:
            problems.append("%s: wanted %r, found %r" % (key, merged[key], actual.get(key)))
    rules = {rule["type"]: rule.get("parameters") or {} for rule in actual.get("rules") or []}
    for rule in merged["rules"]:
        kind = rule["type"]
        if kind not in rules:
            problems.append("rule %s is missing" % kind)
            continue
        for key, value in (rule.get("parameters") or {}).items():
            if rules[kind].get(key) != value:
                problems.append("%s.%s: wanted %r, found %r" % (kind, key, value, rules[kind].get(key)))
    return problems


def origin_repository(where=None):
    """OWNER/NAME of `origin` in `where` (default: the current directory), only when exactly on github.com.

    The URL is never printed: it can carry a token.
    """
    ask = "no GitHub repository found from `origin` here: pass --repo OWNER/NAME"
    try:
        url = git.git(Path.cwd() if where is None else where, "remote", "get-url", "origin")
    except errors.FactoryError:
        raise errors.FactoryError(ask) from None
    if "://" in url:
        parts = urlsplit(url)
        host, path = parts.hostname or "", parts.path
    else:  # user@host:owner/name, or a local path
        head, _, path = url.partition(":")
        host = head.rpartition("@")[2] if "/" not in head else ""
    name = path.strip("/")
    name = name[:-4] if name.endswith(".git") else name
    if host.lower() != "github.com" or not options.REPO_RE.fullmatch(name) or ".." in name.split("/"):
        raise errors.FactoryError(ask)
    return name


@contextlib.contextmanager
def github_com(pinned):
    """With `pinned`, `gh` talks to github.com whatever GH_HOST or its login says."""
    before = os.environ.get("GH_HOST")
    if pinned:
        os.environ["GH_HOST"] = "github.com"
    try:
        yield
    finally:
        if pinned and before is None:
            del os.environ["GH_HOST"]
        elif pinned:
            os.environ["GH_HOST"] = before


def cmd_github_setup(args, log=print):
    """Check the repository ruleset against the factory's; --apply creates or fixes it and reads it back."""
    repo = origin_repository() if args.repo is None else args.repo
    if not options.REPO_RE.fullmatch(repo):
        raise errors.FactoryError("--repo must look like OWNER/NAME")
    log("repository: %s%s" % (repo, " (from origin)" if args.repo is None else ""))
    with github_com(args.repo is None):
        return setup_ruleset(repo, args.apply, log)


def setup_ruleset(repo, apply, log):
    """Compare the ruleset of `repo` with the factory's and, with `apply`, create it or add to it."""
    wanted = json.loads(paths.read_source(RULESET_PATH))
    base = "repos/%s/rulesets" % repo

    def current():
        for item in list_rulesets(repo):
            if item.get("name") == wanted["name"]:
                return gh_api(["%s/%s" % (base, item["id"])])
        return None

    actual = current()
    if actual is None:
        log("missing  ruleset %s" % wanted["name"])
        if not apply:
            log("run again with --apply to create it")
            return 1
        body = wanted
        gh_api(["-X", "POST", base], body)
    else:
        problems = ruleset_drift(wanted, actual)
        for line in problems:
            log("differs  %s" % errors.clean(line))
        if not problems:
            log("ok       ruleset %s has what the factory wants" % wanted["name"])
            return 0
        if HIDDEN_BYPASS in problems:
            log("nothing written: a change could remove bypass actors without showing them")
            return 1
        if not apply:
            log("run again with --apply to add or tighten these; the rest of the ruleset is kept")
            return 1
        body = merge_ruleset(wanted, actual)
        gh_api(["-X", "PUT", "%s/%s" % (base, actual["id"])], body)
    # Read back: GitHub may accept a body and still drop a field (seen with the web import).
    problems = ruleset_drift(body, current() or {})
    for line in problems:
        log("differs  %s" % errors.clean(line))
    if problems:
        log("GitHub did not keep the wanted settings: fix them by hand in the repository rules")
        return 1
    log("applied  ruleset %s (read back and matching)" % wanted["name"])
    return 0
