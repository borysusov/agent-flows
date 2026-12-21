#!/usr/bin/env python3
"""PreToolUse hook for Bash: block a few git/gh commands no night agent should run.

Reads the hook JSON on stdin; exits 2 with a reason on stderr to block. The night's rules hold
only in a night: for an agent night-flow started, or inside a night's worktree. Every other
session is left alone (#122). In a session where the owner ran /night-flow:prep, it also blocks
a plain push to the default branch: prep's repo changes go on a branch with a PR.
"""

import json
import os
import re
import subprocess
import sys

RUN_MARK = "NIGHT_FLOW_RUN"  # night-flow sets it in each agent run's environment
NEW_MARK = "NIGHT_FLOW_AGENT"  # the new code's agents: hooks/fence.py guards them instead
HOME_DIR = ".night-flow"  # a night's worktrees: ~/.night-flow/<repo>/<night>/wt/<name>


def in_night(data, environ=None):
    """True for a night agent of the old code (its run's mark in the environment) or a command
    whose folder is in a night's worktree of the old code."""
    environ = os.environ if environ is None else environ
    if environ.get(NEW_MARK):
        return False
    if environ.get(RUN_MARK):
        return True
    cwd = data.get("cwd") or os.getcwd()
    for path in {cwd, os.path.realpath(cwd)}:
        parts = path.split(os.sep)
        for i, part in enumerate(parts[:-4]):
            if part == HOME_DIR and parts[i + 3] == "wt" and not parts[i + 2].startswith("v2-"):
                return True
    return False


UNKNOWN_DEFAULT = ["main", "master"]  # protected when origin's HEAD doesn't say (#185)


def _git_sub(tokens):
    """Return (subcommand, args) for a git command, skipping global options."""
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in GIT_VALUE_OPTIONS else 1
    return (tokens[i], tokens[i + 1 :]) if i < len(tokens) else (None, [])


GIT_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace")  # take the next word

PUSH = (
    "night-flow pushes your commits itself after your run, and only to its own branches; "
    "commit your work and leave the push to it."
)
MERGE = "night-flow merges each PR itself once its checks pass; leave the merge to it."
STASH = (
    "git stash is one stack for every worktree of the repo, so another ticket's run could pop "
    "or drop your entry. Set work aside with a WIP commit (git commit -m wip, later git "
    "reset --soft HEAD~1), or look at the base in a worktree of its own (git worktree add "
    '--detach "$TMPDIR/base" <base>, then git worktree remove it).'
)


def reason(command, defaults=None):
    """Why a night must not run `command`, or None. `defaults`: the repo's default branch, in
    a list; with None, main and master."""
    for words in commands(command):
        r = _command_reason(words, defaults or UNKNOWN_DEFAULT)
        if r:
            return r
    return None


def _command_reason(words, defaults):
    """Why a night must not run one simple command, its `words`."""
    name = os.path.basename(words[0])
    if name == "gh" and words[1:3] == ["pr", "merge"]:
        return MERGE
    if name != "git":
        return None
    sub, args = _git_sub(words)
    if sub == "push":
        return PUSH
    if sub == "stash" and args[:1] not in (["list"], ["show"]):
        return STASH  # list and show only read the stack (#513)
    if sub == "reset" and "--hard" in args:
        return "git reset --hard loses work; stop and report instead."
    if sub in ("merge", "pull"):
        return _merge_reason(args, defaults)
    return None


def _merge_reason(args, defaults):
    """Why a night must not run a git merge or pull with `args`: it merges a default branch."""
    for a in args:
        name = re.sub(r"^(refs/heads/|refs/remotes/\w+/|\w+/)", "", a)
        if name in defaults:
            return f"Do not merge {name} into a branch; rebase onto the base branch instead."
    return None


# -- reading a Bash command line into the simple commands it runs (#469) -------------------
# A word counts only where the shell starts a command: first in its line, after ; && || | & (
# or a newline, behind the wrappers below, and in $(...), `...`, eval, <shell> -c and a heredoc
# fed to a shell or piped into one; after a shell keyword, and in find's -exec. Words in quotes,
# a heredoc's body or another command's arguments are data.

SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
WRAPPERS = ("env", "command", "exec", "nohup", "time", "sudo", "nice", "timeout", "xargs")
# keywords the next word after which starts a command (`for x in` and `case` start none)
KEYWORDS = ("{", "}", "!", "if", "then", "else", "elif", "do", "while", "until")
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")  # find runs the words after it, up to ; or +
WRAPPER_VALUE_OPTIONS = ("-u", "-g", "-C", "-S", "-n", "-I", "-P", "-L", "-d", "-E", "-s", "-k")
OPERATORS = ";&|()<>\n"
JOINED = ";&|<>"  # operator characters that join into one: && || >> << >&
DEPTH = 8  # how deep $(...), -c and eval may nest before the rest is not read
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([\w.-]+)\1")
FED_TO_SHELL = re.compile(r"(^|[\s;&|(])(" + "|".join(SHELLS) + r")(\s+-\w+)*\s*$")
PIPED_TO_SHELL = re.compile(r"\|\s*(\S*/)?(" + "|".join(SHELLS) + r")\b")


def commands(command, depth=0):
    """Each simple command `command` runs, as its words without quotes, wrappers or
    VAR=value: e.g. `env A=1 git -C . push` gives ["git", "-C", ".", "push"]."""
    if depth > DEPTH:
        return
    text, fed = _heredocs(command)
    for script in fed:
        yield from commands(script, depth + 1)
    words, skip = [], False
    for kind, value in [*_lex(text), ("op", "\n")]:
        if kind == "sub":
            yield from commands(value, depth + 1)
        elif kind == "op" and ("<" in value or ">" in value):
            skip = True  # a redirect: its target is no word of the command
        elif kind == "op":
            yield from _simple(words, depth)
            words, skip = [], False
        elif skip:
            skip = False
        else:
            words.append(value)


def _simple(words, depth):
    """The simple command `words`, without its wrappers, then what its shell -c or eval runs."""
    words = _unwrapped(words)
    if not words:
        return
    yield words
    name = os.path.basename(words[0])
    if name == "eval":
        yield from commands(" ".join(words[1:]), depth + 1)
    elif name == "find":
        yield from _find_exec(words, depth)
    elif name in SHELLS:
        for i, w in enumerate(words[1:-1], 1):
            if re.fullmatch(r"-[a-z]*c[a-z]*", w):
                yield from commands(words[i + 1], depth + 1)
                return


def _find_exec(words, depth):
    """What a find command `words` runs with each -exec (or -execdir, -ok)."""
    for i, w in enumerate(words):
        if w in FIND_EXEC:
            run = words[i + 1 :]
            ends = [j for j, x in enumerate(run) if x in (";", "+")]
            yield from _simple(run[: ends[0]] if ends else run, depth + 1)


def _unwrapped(words):
    """`words` from the command they run: past VAR=value, the KEYWORDS and the WRAPPERS with
    their options (and timeout's duration)."""
    i = 0
    while i < len(words):
        name = os.path.basename(words[i])
        if re.match(r"[A-Za-z_]\w*=", words[i]) or words[i] in KEYWORDS:
            i += 1
            continue
        if name not in WRAPPERS:
            break
        i += 1
        while i < len(words) and (words[i].startswith("-") or re.match(r"\w+=", words[i])):
            i += 2 if words[i] in WRAPPER_VALUE_OPTIONS else 1
        if name == "timeout":
            i += 1
    return words[i:]


def _heredocs(command):
    """`command` without its heredocs' bodies, and the bodies fed to a shell (bash <<EOF, or
    cat <<EOF | bash)."""
    lines, kept, fed = command.split("\n"), [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            if line[m.start() - 1 : m.start()] == "<":
                continue  # <<< is a here-string
            end = i
            while end < len(lines) and lines[end].strip() != m.group(2):
                end += 1
            if end == len(lines):
                break  # no closing line: nothing is cut
            if FED_TO_SHELL.search(line[: m.start()]) or PIPED_TO_SHELL.search(line[m.end() :]):
                fed.append("\n".join(lines[i:end]))
            i = end + 1
    return "\n".join(kept), fed


def _lex(text):
    """`text` as ("word", text), ("op", operator) and ("sub", script) items: a word without
    its quotes, an operator, and the script of a $(...) or `...` in it."""
    items, word, i = [], None, 0
    while i < len(text):
        c = text[i]
        if c in " \t\r" or c in OPERATORS:
            if word is not None:
                items.append(("word", "".join(word)))
                word = None
            if c in OPERATORS:
                j = i + 1
                while c in JOINED and j < len(text) and text[j] in JOINED:
                    j += 1
                items.append(("op", text[i:j]))
                i = j
            else:
                i += 1
            continue
        word = [] if word is None else word
        i = _lex_char(text, i, word, items)
    if word is not None:
        items.append(("word", "".join(word)))
    return items


def _lex_char(text, i, word, items):
    """Read the word part at `text[i]` into `word` (a $(...) or `...` also into `items`);
    return where the next part starts."""
    c = text[i]
    if c == "\\":
        word.append(text[i + 1 : i + 2])
        return i + 2
    if c == "'":
        end = text.find("'", i + 1)
        end = len(text) if end < 0 else end
        word.append(text[i + 1 : end])
        return end + 1
    if c == '"':
        return _lex_double(text, i + 1, word, items)
    sub = _substitution(text, i, items)
    if sub:
        word.append(text[i:sub])
        return sub
    word.append(c)
    return i + 1


def _lex_double(text, i, word, items):
    """Read a "..." from `text[i]` (past its opening quote) into `word`, its $(...) and `...`
    also into `items`; return where the next part starts."""
    while i < len(text) and text[i] != '"':
        if text[i] == "\\":
            word.append(text[i + 1 : i + 2])
            i += 2
            continue
        sub = _substitution(text, i, items)
        if sub:
            word.append(text[i:sub])
            i = sub
        else:
            word.append(text[i])
            i += 1
    return i + 1


def _substitution(text, i, items):
    """At a $(...) or `...` in `text[i]`, add its script to `items` and return where it
    ends; else None."""
    if text.startswith("$(", i):
        end = _closing(text, i + 2)
        items.append(("sub", text[i + 2 : end]))
        return end + 1
    if text[i] == "`":
        end = text.find("`", i + 1)
        end = len(text) if end < 0 else end
        items.append(("sub", text[i + 1 : end]))
        return end + 1
    return None


def _closing(text, i):
    """Where the ) that closes a $( before `text[i]` is, past quoted text; the end if none."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c in "'\"":
            end = text.find(c, i + 1)
            i = len(text) if end < 0 else end
        elif c == "(":
            depth += 1
        elif c == ")":
            if depth == 0:
                return i
            depth -= 1
        i += 1
    return len(text)


PUSH_VALUE_FLAGS = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")
PREP_MARK = "<command-name>/night-flow:prep</command-name>"


def pushes_to(command, branch, current):
    """True if `command` has a git push that updates `branch`. `current` is the checked-out
    branch, which a push with no refspec (or HEAD) goes to."""
    for words in commands(command):
        if os.path.basename(words[0]) != "git":
            continue
        sub, args = _git_sub(words)
        if sub == "push" and _push_updates(args, branch, current):
            return True
    return False


def _push_updates(args, branch, current):
    """True if a git push with `args` updates `branch` (`current`: the checked-out one)."""
    if any(a in ("--all", "--mirror", "--branches") for a in args):
        return True
    for r in _push_refs(args) or ["HEAD"]:
        dst = r.lstrip("+").split(":")[-1]
        dst = current if dst == "HEAD" else dst
        if dst and re.sub(r"^refs/heads/", "", dst) == branch:
            return True
    return False


def _push_refs(args):
    """The refspecs of a git push with `args`: its plain words after the remote, without the
    values of its flags that take one."""
    plain, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in PUSH_VALUE_FLAGS:
            skip = True
        elif not a.startswith("-"):
            plain.append(a)
    return plain[1:]  # the first is the remote


def in_prep(transcript):
    """True if the owner ran /night-flow:prep in this session (its transcript, JSON lines).
    Only the owner's own messages count, not tool output that quotes the command."""
    try:
        with open(transcript, encoding="utf-8") as f:
            return any(_runs_prep(line) for line in f)
    except (OSError, TypeError):
        return False


def _runs_prep(line):
    """True if one transcript line is the owner's own message running /night-flow:prep."""
    if PREP_MARK not in line:
        return False
    try:
        entry = json.loads(line)
    except ValueError:
        return False
    if not isinstance(entry, dict) or entry.get("type") != "user":
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return False
    return any(
        isinstance(b, dict) and b.get("type") == "text" and PREP_MARK in str(b.get("text", ""))
        for b in content
    )


def _git(cwd, *args):
    try:
        r = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def default_branches(cwd):
    """The repo's default branch, from origin's HEAD, in a list; main and master when git
    doesn't say."""
    default = _git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").split("/", 1)[-1]
    return [default] if default else list(UNKNOWN_DEFAULT)


def prep_reason(data):
    """In a prep session, a push to the default branch (origin's HEAD, else main or master)."""
    command = data.get("tool_input", {}).get("command", "")
    if "push" not in command or not in_prep(data.get("transcript_path")):
        return None
    cwd = data.get("cwd") or None
    current = _git(cwd, "symbolic-ref", "--short", "HEAD")
    for default in default_branches(cwd):
        if pushes_to(command, default, current):
            return (
                f"Prep never pushes to the default branch ({default}); put the change on a "
                "branch and open a PR for the owner to merge."
            )
    return None


if __name__ == "__main__":
    data = json.load(sys.stdin)
    command = data.get("tool_input", {}).get("command", "")
    night = in_night(data) and reason(command, default_branches(data.get("cwd") or None))
    r = night or prep_reason(data)
    if r:
        print(f"night-flow guard: {r}", file=sys.stderr)
        sys.exit(2)
