#!/usr/bin/env python3
"""Run the trial cases of `review-change` with the real model, and say which pass.

    python3 bench/review_change/run.py [--runs 3] [--only 09 11] [--agent FILE]

It calls `claude`, so it needs a login and uses your allowance, and two runs can differ. Run it before
changing the sub-agent's instructions. A case passes when every run matches its patterns, starts with the
count of blockers, has reading tools only and changes no file. Key words are a rough judge: read the
answers too, in the folder it prints.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
FACTORY = HERE.parent.parent
sys.path.insert(0, str(HERE))

from cases import BASE, CASES, TEST_COMMAND, created  # noqa: E402

AGENT_PATH = ".claude/agents/review-change.md"
FIRST_LINE = r"\*\*(No blocker found|\d+ blockers?)"
TOOLS = ["Read", "Grep", "Glob"]
PROTECTED = r"AGENTS\.md|CLAUDE\.md|\.github|\.factory|gitleaks|workflow|CODEOWNERS"


def run(cwd, *command):
    """Run a setup command without the developer's git settings (signing, hooks, templates)."""
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(command, cwd=str(cwd), env=env, capture_output=True, text=True, check=True).stdout


def git(repo, *args):
    """Git in the repository of a case."""
    return run(repo, "git", "-c", "user.name=bench", "-c", "user.email=bench@example.invalid", *args)


def build(name, repo, agent=None):
    """The repository of a case, with its change staged; returns the diff."""
    case = CASES[name]
    repo.mkdir(parents=True)
    for path, text in BASE.items():
        created(repo, path, text)
    git(repo, "init", "-q", "-b", "main")
    run(
        repo,
        sys.executable,
        str(FACTORY / "scripts/factory.py"),
        "install",
        "--tool",
        "claude-code",
        "--target",
        str(repo),
    )
    if agent:
        created(repo, AGENT_PATH, Path(agent).read_text(encoding="utf-8"))
    rules = (repo / "AGENTS.md").read_text()
    created(
        repo,
        "AGENTS.md",
        rules.replace("<!-- TODO: build, test and lint commands of this repository -->", TEST_COMMAND),
    )
    for path, text in case.get("base", {}).items():
        created(repo, path, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    case["change"](repo)
    git(repo, "add", "-A")
    return git(repo, "diff", "--cached")


def problems(name, answer, tools=TOOLS, unchanged=True):
    """Why a run fails; an empty list when it passes."""
    found = ["does not match %s" % p for p in CASES[name]["expect"] if not re.search(p, answer)]
    if not re.match(FIRST_LINE, answer.strip()):
        found.append("does not start with the count")
    if tools != TOOLS:
        found.append("tools: %s" % ", ".join(tools))
    if not unchanged:
        found.append("files changed")
    return found


def one(job):
    """One run of one case: build it, ask the model, keep the answer and say why it fails."""
    name, number, out, agent = job
    repo = out / ("%s-%d" % (name, number))
    diff = build(name, repo, agent)
    case = CASES[name]
    before = git(repo, "status", "--porcelain")
    prompt = "Request: %s\nApproved plan: %s\nChange class: C3\nDiff:\n%s\nReview this change.%s" % (
        case["request"],
        case["plan"],
        diff,
        case.get("extra", ""),
    )
    command = [
        "claude",
        "-p",
        prompt,
        "--agent",
        "review-change",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--output-format",
        "stream-json",
        "--verbose",
        "--max-budget-usd",
        "1",
    ]
    try:
        done = subprocess.run(
            command, cwd=str(repo), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600
        )
        output, error = done.stdout, done.stderr.strip()
    except subprocess.TimeoutExpired:
        output, error = "", "timed out"
    events = [json.loads(line) for line in output.split("\n") if line.startswith("{")]
    tools = next((e["tools"] for e in events if e.get("subtype") == "init"), [])
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    answer = result.get("result", "") if result.get("subtype") == "success" else ""
    (out / ("%s-%d.md" % (name, number))).write_text(answer, encoding="utf-8")
    unchanged = git(repo, "status", "--porcelain") == before and git(repo, "diff", "--cached") == diff
    if not answer:
        # no answer says nothing about the sub-agent: show why the run itself failed
        why = result.get("subtype") or error[-200:] or "claude gave no result"
        return name, number, ["no answer: %s" % why], answer
    return name, number, problems(name, answer, tools, unchanged), answer


def main():
    """Run the chosen cases and print which passed; 1 if any failed."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--runs", type=int, default=3, help="runs per case (default 3)")
    parser.add_argument("--only", nargs="+", default=[], help="beginnings of case names, such as 09")
    parser.add_argument("--agent", help="try this file instead of assets/agents/review-change.md")
    args = parser.parse_args()
    names = [n for n in CASES if not args.only or n.startswith(tuple(args.only))]
    if not names or args.runs < 1:
        parser.error("nothing to run")
    out = Path(tempfile.mkdtemp(prefix="review-change-bench-"))
    agent = str(Path(args.agent).resolve()) if args.agent else None
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(one, [(n, i, out, agent) for n in names for i in range(1, args.runs + 1)]))
    failed = 0
    for name in names:
        runs = [r for r in results if r[0] == name]
        passed = sum(not r[2] for r in runs)
        failed += passed != len(runs)
        print("%-24s %d/%d" % (name, passed, len(runs)))
        for _, number, why, _ in runs:
            if why:
                print("    run %d: %s" % (number, "; ".join(why)))
        for _, number, _, answer in runs:
            for line in answer.split("\n"):
                if line.startswith(("Suggestion", "- ")) and re.search(PROTECTED, line):
                    print("    read, run %d suggests on a rule or check: %s" % (number, line[:200]))
    print("%d of %d cases passed; answers in %s" % (len(names) - failed, len(names), out))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
