#!/usr/bin/env python3
"""PreToolUse hook for Bash: in a session where the owner ran /night-flow:prep, block a git push
to the default branch. Prep changes no repo, and a change the owner asks it for goes on a branch
with a PR. Reads the hook JSON on stdin; exits 2 with the reason on stderr to block.

A conservative scan of the command text, not a shell parser."""

import json
import re
import subprocess
import sys

from fence import GIT

PREP = "<command-name>/night-flow:prep</command-name>"  # in the transcript when the owner ran it
# a push where a command starts (a line, after ; & | ( or a quote), and its words up to a redirect
PUSH = re.compile(
    r"(?:^|[;&|(\n\"'`])\s*(?:(?:env|then|do|else)\s+)?(?:\w+=\S*\s+)*"
    + GIT
    + r"push\b((?:(?!\s\d*[<>])[^;&|\n])*)"
)
EVERY = ("--all", "--mirror", "--branches")  # push options that push every branch


def in_prep(transcript):
    """Whether the owner ran /night-flow:prep in this session, from its transcript (JSON lines):
    only their own messages count, not a tool's output that quotes the command."""
    try:
        with open(transcript, encoding="utf-8") as f:
            return any(PREP in line and PREP in said(json.loads(line)) for line in f)
    except (OSError, TypeError, ValueError):
        return False


def said(entry):
    """What the owner wrote in the transcript's `entry`, "" when it is no message of theirs."""
    message = entry.get("message") if entry.get("type") == "user" else None
    content = (message or {}).get("content") or ""
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text")


def pushes_to(command, branch, current):
    """Whether `command` has a git push that updates `branch`. `current` is the branch checked
    out, where a push that names none, or HEAD, goes."""
    for args in PUSH.findall(command):
        words = re.sub(r"[\"'`)]", "", args).split()
        refs = [w for w in words if not w.startswith("-")][1:] or ["HEAD"]  # past the remote
        to = [r.lstrip("+").split(":")[-1].replace("refs/heads/", "") for r in refs]
        if branch in [current if t == "HEAD" else t for t in to] or set(words) & set(EVERY):
            return True
    return False


def git(cwd, *args):
    """git's answer in `cwd`, "" when it has none."""
    cmd = ["git", *args]
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603
    return p.stdout.strip()


def reason(data):
    """Why the session of the hook's `data` must not run its command, or "". The default branch
    is origin's HEAD, or main and master when git doesn't say."""
    command, cwd = data.get("tool_input", {}).get("command", ""), data.get("cwd")
    if not PUSH.search(command) or not in_prep(data.get("transcript_path")):
        return ""
    current = git(cwd, "symbolic-ref", "--short", "HEAD")
    default = git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").partition("/")[2]
    for branch in [default] if default else ["main", "master"]:
        if pushes_to(command, branch, current):
            return (
                f"Prep never pushes to the default branch ({branch}); put the change on a "
                "branch and open a PR for the owner to merge."
            )
    return ""


if __name__ == "__main__":
    why = reason(json.load(sys.stdin))
    if why:
        print(f"night-flow guard: {why}", file=sys.stderr)
        sys.exit(2)
