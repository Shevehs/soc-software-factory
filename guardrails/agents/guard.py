#!/usr/bin/env python3
"""Pre-tool hook of Claude Code and GitHub Copilot: refuse what an agent must not do (socle rule 2).

Force pushes, pushes to main or master, merging and approving a pull request. For Copilot, which has no
deny rules, also reading a secret file with its file tools, and editing this guard or its hook file with its
edit tools. It reads the text of the command, so it can be worked around: the GitHub ruleset is what blocks a
merge. Exit 2 refuses; anything else lets the call through, including an error in this script.
"""

import collections
import fnmatch
import json
import os
import re
import subprocess
import sys

DEFAULT_BRANCHES = ("main", "master")
# the files the Claude Code settings deny; a test keeps the two lists the same
SECRET_NAMES = (".env", ".env.local", ".env.*.local", ".env.production", "*.pem", "*.key")
SECRET_FOLDERS = ("~/.ssh", "~/.aws", "~/.azure", "~/.config/gcloud")
SECRET_HOME_FILES = ("~/.databrickscfg", "~/.netrc")
SHELLS = ("bash", "sh", "zsh")
KEYWORDS = ("if", "then", "else", "elif", "while", "until", "do", "!", "{", "}")
# programs that run the rest of their arguments, with their options that take a value
WRAPPERS = {
    "command": (),
    "env": ("-u", "--unset", "-C", "--chdir"),
    "exec": ("-a",),
    "nice": ("-n", "--adjustment"),
    "nohup": (),
    "sudo": ("-u", "--user", "-g", "--group", "-h", "-p", "-C", "-D", "-r", "-t"),
    "time": (),
    "timeout": ("-k", "--kill-after", "-s", "--signal"),
}


# a path an output redirection writes, among the commands `Reader` finds
Written = collections.namedtuple("Written", "path")


class Reader:
    """Splits a shell line into its simple commands, those of substitutions and shell heredocs included.

    `found` receives each command as a list of words, in the order the shell would run them, with
    "(" and ")" around the commands of a subshell.
    """

    def __init__(self, text, found):
        self.text, self.found, self.pos = text, found, 0

    def read(self, closer=None):
        """Read commands up to `closer` (")" or a backtick), or to the end of the text."""
        words, word, heredocs, depth = [], None, [], 0
        skip = False  # the next word is the target of a redirection
        text = self.text

        def end_word():
            nonlocal word, skip
            if word is not None:
                if not skip:
                    words.append(word)
                elif skip == "out" and not re.fullmatch(r"\d+|-", word):  # not the `1` of `2>&1`
                    self.found.append(Written(word))
                word, skip = None, False

        def end_command():
            nonlocal words, skip
            end_word()
            if words:
                self.found.append(words)
            words, skip = [], False

        while self.pos < len(text):
            char = text[self.pos]
            if char == closer and not depth:
                self.pos += 1
                end_command()
                return
            if char == "\\":
                if text[self.pos + 1 : self.pos + 2] != "\n":
                    word = (word or "") + text[self.pos + 1 : self.pos + 2]
                self.pos += 2
            elif char == "'":
                end = text.index("'", self.pos + 1)
                word = (word or "") + text[self.pos + 1 : end]
                self.pos = end + 1
            elif char == '"':
                word = (word or "") + self.double_quoted()
            elif char == "`" or text.startswith("$(", self.pos):
                word = (word or "") + self.substitution()
            elif char == "#" and word is None:
                end = text.find("\n", self.pos)
                self.pos = len(text) if end < 0 else end
            elif char in " \t\r":
                end_word()
                self.pos += 1
            elif char in "<>" or text.startswith("&>", self.pos):
                if word is not None and word.isdigit():
                    word = None  # the file descriptor of `2>&1`
                end_word()
                if text.startswith("<<", self.pos) and not text.startswith("<<<", self.pos):
                    heredocs.append(self.heredoc_start(words))
                elif text[self.pos + 1 : self.pos + 2] == "(":
                    self.pos += 1  # process substitution: its commands run
                    word = self.substitution()
                else:
                    operator = re.compile(r"<<<|&>>?|>>|>\||>&|<&|<>|<|>").match(text, self.pos)[0]
                    self.pos += len(operator)
                    skip = "out" if ">" in operator else "in"
            elif char == "\n":
                end_command()
                self.pos += 1
                for heredoc in heredocs:
                    self.heredoc_body(*heredoc)
                heredocs = []
            elif char in ";&|()":
                end_command()
                if char in "()":
                    self.found.append(char)
                depth += {"(": 1, ")": -1}.get(char, 0)
                self.pos += 1
            else:
                word = (word or "") + char
                self.pos += 1
        end_command()
        if closer:
            raise ValueError("unterminated substitution")

    def double_quoted(self):
        """The content of the double-quoted string that starts here."""
        out = []
        self.pos += 1
        while self.text[self.pos : self.pos + 1] != '"':
            if self.pos >= len(self.text):
                raise ValueError("unterminated quote")
            if self.text[self.pos] == "\\":
                out.append(self.text[self.pos + 1 : self.pos + 2])
                self.pos += 2
            elif self.text[self.pos] == "`" or self.text.startswith("$(", self.pos):
                out.append(self.substitution())
            else:
                out.append(self.text[self.pos])
                self.pos += 1
        self.pos += 1
        return "".join(out)

    def substitution(self):
        """Read the `$(...)`, `<(...)` or backtick substitution that starts here; returns a placeholder."""
        if self.text.startswith("$((", self.pos):
            end = self.text.find("))", self.pos)
            if end >= 0:  # arithmetic: `<<` there is not a heredoc
                self.pos = end + 2
                return "$()"
        self.found.append("(")
        if self.text[self.pos] == "`":
            self.pos += 1
            self.read("`")
        else:
            self.pos += 2 if self.text.startswith("$(", self.pos) else 1
            self.read(")")
        self.found.append(")")
        return "$()"

    def heredoc_start(self, words):
        """Read `<<[-] WORD`; returns (terminator, strip tabs, quoted, the command that receives it)."""
        match = re.compile(r"<<(-?)[ \t]*((?:'[^']*'|\"[^\"]*\"|\\.|[^\s;&|<>()'\"\\])*)").match(
            self.text, self.pos
        )
        self.pos = match.end()
        terminator = re.sub(r"['\"\\]", "", match[2])
        return terminator, bool(match[1]), terminator != match[2], words

    def heredoc_body(self, terminator, strip_tabs, quoted, owner):
        """Skip a heredoc body. It is data, unless a shell reads it or it holds substitutions."""
        tabs = r"\t*" if strip_tabs else ""
        end = re.compile(r"^%s%s$" % (tabs, re.escape(terminator)), re.M).search(self.text, self.pos)
        if not end:
            return  # not a heredoc after all: read the lines as commands
        body = self.text[self.pos : end.start()]
        self.pos = end.end() + 1
        command = unwrap(owner)
        if command and os.path.basename(command[0]) in SHELLS:
            self.found.append("(")
            Reader(body, self.found).read()
            self.found.append(")")
        elif not quoted:
            reader = Reader(body, self.found)
            for match in re.finditer(r"(?<!\\)(\$\(|`)", body):
                if match.start() >= reader.pos:
                    reader.pos = match.start()
                    reader.substitution()


def after_options(args, with_value):
    """`args` from the first word that is not an option or an option's value."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in with_value else 1
    return args[index:]


def unwrap(words):
    """The command without the shell keywords, assignments and wrappers in front of it."""
    while words:
        name = os.path.basename(words[0])
        if words[0] in KEYWORDS or re.match(r"[A-Za-z_]\w*=", words[0]):
            words = words[1:]
        elif name in WRAPPERS:
            words = after_options(words[1:], WRAPPERS[name])
            if name == "timeout":
                words = words[1:]  # the duration
        else:
            break
    return words


def git_output(cwd, *args):
    """What `git ARGS` prints in `cwd`, or None when it fails."""
    proc = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def readable(folder):
    """True when the text says which folder it is: not `cd -`, a variable or a substitution."""
    return folder != "-" and "$" not in folder


def switched_to(command, args, cwd):
    """The branch `git switch` or `git checkout` moves to; None when it does not change or cannot be told."""
    for flag, value in zip(args, args[1:]):
        if re.fullmatch(r"-\w*[bBcC]|--create|--force-create|--orphan", flag):
            return value
    for arg in args:
        flag, equals, value = arg.partition("=")
        if equals and flag in ("--create", "--force-create", "--orphan"):
            return value
    if "--" in args:
        return None
    names = [a for a in args if not a.startswith("-")]
    if len(names) != 1:
        return None
    if command == "checkout" and names[0] not in DEFAULT_BRANCHES:
        if git_output(cwd, "show-ref", "--verify", "--quiet", "refs/heads/" + names[0]) is None:
            return None  # most likely a file
    return names[0]


def push_reason(args, cwd, branch):
    """Why `git push ARGS` is refused, or None; `branch` is what the line switched to, if it did."""
    options, positional, skip = [], [], False
    for arg in args:
        if skip:
            skip = False
        elif arg.startswith("-"):
            options.append(arg)
            skip = arg in ("-o", "--push-option", "--repo", "--receive-pack")
        else:
            positional.append(arg)
    forced = any(
        o in ("--force", "--mirror") or o.startswith("--force-with-lease") or re.fullmatch(r"-\w*f\w*", o)
        for o in options
    )
    if forced or any(p.startswith("+") for p in positional):
        return "no force push"
    if "--all" in options or "--branches" in options:
        return "`git push --all` includes the default branch"
    specs = positional[1:]
    if not specs and "--tags" not in options:
        specs = ["HEAD"]
    for spec in specs:
        name = re.sub(r"^(refs/)?heads/", "", spec.split(":")[-1])
        if name in ("HEAD", "@", "$()"):  # a substitution is most likely the current branch
            name = branch or git_output(cwd, "symbolic-ref", "--short", "-q", "HEAD") or ""
        if name in DEFAULT_BRANCHES:
            return "no push to %s: work on a branch and open a pull request" % name
    return None


def gh_reason(args):
    """Why `gh ARGS` is refused, or None."""
    words = after_options(args, ("-R", "--repo"))
    if words[:1] != ["pr"]:
        return None
    words = after_options(words[1:], ("-R", "--repo"))
    if words[:1] == ["merge"]:
        return "a person merges pull requests"
    if words[:1] == ["review"]:
        if any(w.startswith("--approve") or re.fullmatch(r"-[crb]*a[crb]*", w) for w in words[1:]):
            return "a person approves pull requests"
    return None


def option_values(args, names):
    """The values given to the options `names`, joined to them or not."""
    found = []
    for index, arg in enumerate(args):
        for name in names:
            # a short option may end a group (`-sSLo`) and hold its value (`-ofile`)
            short = len(name) == 2 and re.fullmatch(r"-[A-Za-z]*?%s(.*)" % name[1], arg)
            if arg == name or (short and not short[1]):
                found += args[index + 1 : index + 2]
            elif short:
                found.append(short[1].lstrip("="))
            elif arg.startswith(name + "="):
                found.append(arg[len(name) + 1 :])
    return found


def operands(args, with_value=()):
    """The arguments that are neither options nor their values."""
    found, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg.startswith("-") and arg != "-":
            skip = arg in with_value
        else:
            found.append(arg)
    return found


def changed_by(name, args):
    """The paths a command changes, for the common commands that change files; a partial list by nature."""
    if name in ("rm", "unlink", "tee"):
        return operands(args)
    if name == "truncate":
        return operands(args, ("-s", "--size", "-r", "--reference"))
    if name == "mv":  # what is moved away is gone too
        return operands(args) + option_values(args, ("-t", "--target-directory"))
    if name in ("cp", "install", "ln"):
        target = option_values(args, ("-t", "--target-directory"))
        paths = operands(args, ("-m", "--mode", "-o", "--owner", "-g", "--group", "-t", "--target-directory"))
        return target or paths[1:][-1:]
    if name == "sed" and any(re.match(r"-[nErs]*i|--in-place", arg) for arg in args):
        scripted = any(arg.startswith(("-e", "-f", "--expression", "--file")) for arg in args)
        paths = operands(args, ("-e", "-f", "--expression", "--file"))
        return paths if scripted else paths[1:]
    if name == "dd":
        return [arg[3:] for arg in args if arg.startswith("of=")]
    if name == "curl":
        return option_values(args, ("-o", "--output"))
    if name == "git":
        rest = after_options(args, ("-C", "-c", "--git-dir", "--work-tree", "--namespace"))
        command, after = rest[:1], rest[1:]
        if command not in (["mv"], ["rm"], ["restore"], ["checkout"]):
            return []
        if command == ["rm"] and "--cached" in after:
            return []  # the file stays on disk
        if (
            command == ["restore"]
            and {"--staged", "-S"} & set(after)
            and not {"--worktree", "-W"} & set(after)
        ):
            return []
        folder = os.path.join("", *option_values(args[: len(args) - len(rest)], ("-C",)))
        return [os.path.join(folder, path) for path in operands(after, ("-s", "--source", "-b", "-B"))]
    return []


def changes_protected(name, args, line, cwd):
    """True when the command changes a protected file, as far as its words show it."""
    paths, gathered = changed_by(name, args), []
    if name == "xargs":  # the paths may come from earlier in the line
        rest = after_options(args, ("-I", "-n", "-P", "-L", "-d"))
        if rest[:1] and os.path.basename(rest[0]) in ("rm", "mv", "unlink", "truncate"):
            paths = rest[1:]
            gathered = [word for words in line if isinstance(words, list) for word in words]
    # a folder named on the way to the list (`cd .github`) is not what gets removed: files only
    return any(is_protected(path, cwd, folders=True) for path in paths) or any(
        is_protected(path, cwd) for path in gathered
    )


def switches_hooks_off(name, args):
    """True for `copilot config` setting `disableAllHooks` to anything but false."""
    if name != "copilot" or args[:1] != ["config"] or "--rm" in args:
        return False
    words = operands(args[1:])
    return words[:1] == ["disableAllHooks"] and words[1:2] not in ([], ["false"])


def reason(text, cwd, protect=False):
    """Why the command line is refused, or None.

    With `protect` (GitHub Copilot), changing the guard or a settings file that can switch it off is refused
    too, as far as the text of the command shows it.
    """
    found = []
    try:
        Reader(text, found).read()
    except ValueError:  # unterminated quote: still judge what came before, the shell runs it
        pass
    branch = None  # the branch the line has switched to
    lost = False  # a `cd` went somewhere the text does not say: what it led to stays in its subshell
    outside = []  # where the shell was before each open subshell
    for words in found:
        if isinstance(words, Written):
            if protect and is_protected(words.path, cwd):
                return PROTECTED
            continue
        if words == "(":
            outside.append((cwd, branch, lost))
            continue
        if words == ")":
            if outside:
                before = outside.pop()
                if (before[0], before[2]) != (cwd, lost):  # a `cd` stays inside, a branch switch does not
                    cwd, branch, lost = before
            continue
        words = unwrap(words)
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        why = None
        if protect:
            if switches_hooks_off(name, args):
                return PROTECTED
            if changes_protected(name, args, found, cwd):
                return PROTECTED
        if name == "cd":
            where = ["-"] if "-" in args else after_options(args, ())
            target = where[0] if where else "~"
            if readable(target):  # otherwise judge the rest where the line already is
                cwd = os.path.join(cwd, os.path.expanduser(target))
                branch = None
                lost = lost and not target.startswith(("/", "~"))
            else:
                lost = True
        elif name == "git":
            there, unknown = cwd, False
            for flag, value in zip(args, args[1:]):
                if flag == "-C" and readable(value):
                    there = os.path.join(there, os.path.expanduser(value))
                elif flag == "-C":
                    unknown = True
            args = after_options(args, ("-C", "-c", "--git-dir", "--work-tree", "--namespace"))
            if args[:1] == ["push"]:
                why = push_reason(args[1:], there, branch if there == cwd else None)
            elif args[:1] in (["switch"], ["checkout"]) and there == cwd and not unknown:
                branch = switched_to(args[0], args[1:], cwd) or branch
        elif name == "gh":
            why = gh_reason(args)
        elif name in SHELLS:
            for flag, value in zip(args, args[1:]):
                if re.fullmatch(r"-\w*c", flag):
                    why = reason(value, cwd, protect)
        if why:
            return why
    return None


def is_secret(path, cwd):
    """True when `path`, or what it links to, is one of the secret files."""
    full = os.path.join(cwd, os.path.expanduser(path))
    for found in (os.path.normpath(full), os.path.realpath(full)):
        name = os.path.basename(found).lower()
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in SECRET_NAMES):
            return True
        if found in [os.path.expanduser(p) for p in SECRET_HOME_FILES]:
            return True
        # ignoring case, as the file system of macOS does
        inside = (found + os.sep).lower()
        if any(inside.startswith((os.path.expanduser(f) + os.sep).lower()) for f in SECRET_FOLDERS):
            return True
    return False


def strings(value):
    """Every string in tool arguments, but not what is searched for."""
    if isinstance(value, str):
        if not value.startswith("!"):  # a glob that leaves files out
            yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in ("pattern", "query", "regex"):
                yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def is_guard_file(path, cwd):
    """True when `path` is this script or the hook file beside it, which is where Copilot installs them."""
    here = os.path.dirname(os.path.realpath(__file__))
    own = [os.path.realpath(__file__), os.path.join(here, "factory-guard.json")]
    try:
        found = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    except (OSError, ValueError):  # not a path: the text of a file, say
        return False
    return found.lower() in [p.lower() for p in own]


# settings files that can switch the hooks off (`disableAllHooks`), wherever they are
SWITCH_FILES = ("*/.github/copilot/settings*.json", "*/.claude/settings*.json")
HOLDING_FOLDERS = ("*/.github", "*/.github/hooks", "*/.github/copilot", "*/.claude", "*/.claude/hooks")
CLAUDE_WRITERS = ("Edit", "Write", "NotebookEdit")
PROTECTED = "a person changes the guard and the settings that can switch it off"
# arguments that hold file content, not the file written
CONTENT_KEYS = ("content", "file_text", "insert_text", "new_str", "new_string", "old_str", "old_string")
PATCH_PATH = re.compile(r"(?m)^[ \t]*\*\*\* (?:(?:Add|Update|Delete) File|Move to):[ \t]*(.*?)[ \t\r]*$")
WRITERS = ("edit", "create", "apply_patch", "str_replace_editor")


def is_protected(path, cwd, folders=False):
    """True when changing `path` changes the guard or a switch file; `folders` counts those that hold one."""
    if not readable(path):
        return False
    if is_guard_file(path, cwd) or is_switch_file(path, cwd):
        return True
    if not folders:
        return False
    try:
        full = os.path.join(cwd, os.path.expanduser(path))
        found = [os.path.normpath(full).lower(), os.path.realpath(full).lower()]
    except (OSError, ValueError):
        return False
    home = os.path.normpath(os.path.expanduser("~/.copilot")).lower()
    return any(
        name == home or any(fnmatch.fnmatchcase(name, pattern) for pattern in HOLDING_FOLDERS)
        for name in found
    )


def mcp_reason(tool, args):
    """Why a GitHub MCP call is refused, or None. How Copilot prefixes the name is not documented."""
    if tool.endswith("merge_pull_request"):
        return "a person merges pull requests"
    if not isinstance(args, dict):
        return None
    if tool.endswith("pull_request_review_write") and str(args.get("event")).upper() == "APPROVE":
        return "a person approves pull requests"
    writes = tool.endswith(("push_files", "create_or_update_file", "delete_file"))
    if writes and "owner" in args and "repo" in args:  # other servers have tools of the same names
        branch = re.sub(r"^(refs/)?heads/", "", str(args.get("branch")))
        if branch in DEFAULT_BRANCHES:
            return "no write to %s: work on a branch and open a pull request" % branch
    return None


def is_switch_file(path, cwd):
    """True when writing `path` could switch the hooks off."""
    try:
        full = os.path.join(cwd, os.path.expanduser(path))
        found = [os.path.normpath(full), os.path.realpath(full)]
    except (OSError, ValueError):
        return False
    homes = ["~/.copilot"] + [
        os.environ[v] for v in ("COPILOT_HOME", "CLAUDE_CONFIG_DIR") if os.environ.get(v)
    ]
    own = [os.path.join(os.path.expanduser(home), "settings.json") for home in homes]
    own = [os.path.normpath(p).lower() for p in own] + [os.path.realpath(p).lower() for p in own]
    return any(
        name.lower() in own or any(fnmatch.fnmatchcase(name.lower(), p) for p in SWITCH_FILES)
        for name in found
    )


def written(args, patch=False):
    """The paths a writing tool would change: its path arguments, or those of the patch it carries.

    `patch` is for `apply_patch`, where a patch is read under any key.
    """
    if isinstance(args, str):
        paths = PATCH_PATH.findall(args)
        return paths if paths or "\n" in args else [args]
    if isinstance(args, dict):
        return [
            p
            for key, value in args.items()
            if key not in CONTENT_KEYS or (patch and "*** Begin Patch" in str(value))
            for p in written(value, patch)
        ]
    if isinstance(args, list):
        return [p for value in args for p in written(value, patch)]
    return []


def copilot_reason(event, cwd):
    """Why a GitHub Copilot tool call is refused, or None."""
    tool, args = event["toolName"], event["toolArgs"]
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            if tool != "apply_patch":  # the patch itself, not JSON
                raise
    if tool in ("bash", "powershell"):
        return reason(args["command"], cwd, protect=True)
    why = mcp_reason(tool, args)
    if why:
        return why
    # the names of the path arguments are not documented, so every one is looked at
    viewing = tool == "str_replace_editor" and isinstance(args, dict) and args.get("command") == "view"
    if (tool in ("view", "grep", "rg") or viewing) and any(is_secret(path, cwd) for path in strings(args)):
        return "secret files are not read"
    if tool in WRITERS and not viewing:
        for path in written(args, tool == "apply_patch"):
            if is_guard_file(path, cwd):
                return "a person changes the guard"
            if is_switch_file(path, cwd):
                return "a person changes the settings that can switch the hooks off"
    return None


def claude_reason(event, cwd):
    """Why a Claude Code tool call is refused, or None."""
    tool, args = event.get("tool_name"), event["tool_input"]
    if tool in CLAUDE_WRITERS:  # only the path: the other fields are content
        path = args.get("file_path") or args.get("notebook_path") or ""
        if is_guard_file(path, cwd):
            return "a person changes the guard"
        if is_switch_file(path, cwd):
            return "a person changes the settings that can switch the hooks off"
        return None
    if str(tool).startswith("mcp__"):
        return mcp_reason(tool, args)
    if tool and tool not in ("Bash", "PowerShell", "Monitor") and "command" not in args:
        return None  # a matcher wider than the factory's: nothing to look at
    return reason(args["command"], cwd, protect=True)


def main():
    """Read the hook event on stdin; exit 2 to refuse the call."""
    try:
        event = json.load(sys.stdin)
        cwd = event.get("cwd") or os.getcwd()
        copilot = "toolName" in event
        why = copilot_reason(event, cwd) if copilot else claude_reason(event, cwd)
    except Exception as exc:  # a broken guard must not stop all work
        print("factory guard: not checked (%s)" % type(exc).__name__, file=sys.stderr)
        return 0
    if why:
        message = "factory guard: refused, %s" % why
        if copilot:
            print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": message}))
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
