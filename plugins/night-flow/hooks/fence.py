#!/usr/bin/env python3
"""PreToolUse hook for Bash: for a new code night agent, block only what its environment can't
fence (principle 12): `git stash` but `list` and `show` (one stack for every worktree of the
repo), and `git reset --hard` in a night worktree. Its pushes and merges fail by its
environment. Reads the hook JSON on stdin; exits 2 with the reason on stderr to block.

A conservative scan of the command text, not a shell parser: a false block costs the agent a
retry, not a night."""

import json
import os
import re
import sys

MARK = "NIGHT_FLOW_AGENT"  # the new code sets it in each agent run's environment
# a night worktree of the new code: ~/.night-flow/<owner>-<repo>/v2-<id>/wt/<name>
WORKTREE = re.compile(r"/\.night-flow/[^/]+/v2-[^/]+/wt/[^/]+(/|$)")
GIT = r"\bgit(?:\s+(?:-[Cc]\s+\S+|--?[\w-]+(?:=\S+)?))*\s+"  # git and its global options
STASH = re.compile(GIT + r"stash\b(?!\s+(?:list|show)\b)")
RESET_HARD = re.compile(GIT + r"reset\b[^;&|\n]*\s--hard\b")
WHY_STASH = (
    "git stash is one stack for every worktree of the repo, so another run could pop or drop "
    "your entry. Set work aside with a WIP commit (git commit -m wip, later git reset --soft "
    'HEAD~1), or look at the base in a worktree of its own (git worktree add --detach "$TMPDIR/'
    'base" <base>, then git worktree remove it).'
)
WHY_RESET = "git reset --hard loses work in the night's worktree; stop and report instead."


def in_worktree(cwd):
    return any(WORKTREE.search(p + "/") for p in {cwd, os.path.realpath(cwd)})


def reason(command, cwd, environ):
    """Why a new code night agent must not run `command` in `cwd`, or ""."""
    if not (environ.get(MARK) or in_worktree(cwd)):
        return ""
    if STASH.search(command):
        return WHY_STASH
    if RESET_HARD.search(command) and in_worktree(cwd):
        return WHY_RESET
    return ""


if __name__ == "__main__":
    data = json.load(sys.stdin)
    command, cwd = data.get("tool_input", {}).get("command", ""), data.get("cwd") or os.getcwd()
    why = reason(command, cwd, os.environ)
    if why:
        print(f"night-flow fence: {why}", file=sys.stderr)
        sys.exit(2)
