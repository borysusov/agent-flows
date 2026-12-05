#!/usr/bin/env python3
"""PreToolUse hook for Bash: block a few git/gh commands no agent should run.

Reads the hook JSON on stdin; exits 2 with a reason on stderr to block.
"""

import json
import re
import shlex
import sys

PROTECTED = re.compile(r"^(\+?)(refs/heads/)?(main|night/.+)$")


def _git_sub(tokens):
    """Return (subcommand, args) for a git command, skipping global options."""
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in ("-C", "-c") else 1
    return (tokens[i], tokens[i + 1 :]) if i < len(tokens) else (None, [])


def _segment_reason(tokens):
    if not tokens:
        return None
    if tokens[:3] == ["gh", "pr", "merge"] and "--admin" in tokens:
        return "gh pr merge --admin skips required checks; let the checks pass."
    if tokens[0] != "git":
        return None
    sub, args = _git_sub(tokens)
    if sub == "reset" and "--hard" in args:
        return "git reset --hard loses work; stop and report instead."
    if sub in ("merge", "pull"):
        for a in args:
            if re.fullmatch(r"(\w+/)?main|refs/heads/main", a):
                return "Do not merge main into a branch; rebase onto the base branch instead."
    if sub == "push":
        force = any(a in ("-f", "--force") or a.startswith("--force-with-lease") for a in args)
        refs = [a for a in args if not a.startswith("-")][1:]  # first non-flag is the remote
        if any(r.startswith("+") for r in refs):
            force = True
        if not force:
            return None
        if not refs:
            return "Force push without a branch name; name the branch explicitly."
        for r in refs:
            dst = r.split(":")[-1]
            if PROTECTED.match(dst):
                return f"Force push to protected branch {dst.lstrip('+')} is blocked."
    return None


def reason(command):
    for seg in re.split(r"&&|\|\||[;|\n]", command):
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        r = _segment_reason(tokens)
        if r:
            return r
    return None


if __name__ == "__main__":
    data = json.load(sys.stdin)
    r = reason(data.get("tool_input", {}).get("command", ""))
    if r:
        print(f"night-flow guard: {r}", file=sys.stderr)
        sys.exit(2)
