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
import shlex
import subprocess
import sys

RUN_MARK = "NIGHT_FLOW_RUN"  # night-flow sets it in each agent run's environment
HOME_DIR = ".night-flow"  # a night's worktrees: ~/.night-flow/<repo>/<night>/wt/<name>


def in_night(data, environ=None):
    """True for a night agent (its run's mark in the environment) or a command whose folder is
    in a night's worktree."""
    environ = os.environ if environ is None else environ
    if environ.get(RUN_MARK):
        return True
    cwd = data.get("cwd") or os.getcwd()
    for path in {cwd, os.path.realpath(cwd)}:
        parts = path.split(os.sep)
        for i, part in enumerate(parts[:-4]):
            if part == HOME_DIR and parts[i + 3] == "wt":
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
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")  # `<shell> -c <script>` runs the script's commands
WRAPPING = "$(`{})'\""  # what a word may carry from a subshell, $(...) or quotes a split cut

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


def _segment_reason(tokens, defaults):
    """Why a night must not run one command line's segment (`tokens`), or None. Every word
    that starts a command counts, also behind env, a variable, a subshell or a path."""
    words = [t.strip(WRAPPING) for t in tokens]
    for i, word in enumerate(words):
        r = _command_reason(os.path.basename(word), words[i:], tokens[i:], defaults)
        if r:
            return r
    return None


def _command_reason(name, words, tokens, defaults):
    """Why a night must not run the command `name` with its `words` (`tokens`, as written)."""
    if name == "gh" and words[1:3] == ["pr", "merge"]:
        return MERGE
    if name == "git":
        return _git_reason(words, defaults)
    if name == "eval":
        return reason(" ".join(tokens[1:]), defaults)
    if name in SHELLS:
        for i, t in enumerate(tokens[1:-1], 1):
            if re.fullmatch(r"-[a-z]*c[a-z]*", t):
                return reason(tokens[i + 1], defaults)
    return None


def _git_reason(words, defaults):
    """Why a night must not run the git command `words`."""
    sub, args = _git_sub(words)
    if sub == "push":
        return PUSH
    if sub == "stash":
        return STASH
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


def _segments(command):
    for seg in re.split(r"&&|\|\||[;|\n]", command):
        try:
            yield shlex.split(seg)
        except ValueError:
            yield seg.split()


def reason(command, defaults=None):
    """Why a night must not run `command`, or None. `defaults`: the repo's default branch, in
    a list; with None, main and master."""
    for tokens in _segments(command):
        r = _segment_reason(tokens, defaults or UNKNOWN_DEFAULT)
        if r:
            return r
    return None


PUSH_VALUE_FLAGS = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")
PREP_MARK = "<command-name>/night-flow:prep</command-name>"


def pushes_to(command, branch, current):
    """True if `command` has a git push that updates `branch`. `current` is the checked-out
    branch, which a push with no refspec (or HEAD) goes to."""
    for tokens in _segments(command):
        if not tokens or tokens[0] != "git":
            continue
        sub, args = _git_sub(tokens)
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
