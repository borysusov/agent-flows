#!/usr/bin/env python3
"""Fail if `gh issue list` / `gh pr list` appears without --limit (gh shows only 30).

Run: python3 .github/scripts/check_limit.py [dir ...]   (default: plugins)
"""

import re
import sys
from pathlib import Path

# Shell/markdown form: the command ends at a backtick or an unescaped newline.
SHELL = (re.compile(r"gh\s+(?:issue|pr)\s+(?:list|ls)\b"), re.compile(r"`|(?<!\\)\n"))
# Python form, e.g. github.json("issue", "list", ...): the call ends at the first ")".
# ponytail: a ")" inside a Python arg string ends it early; needs a real parser if that happens.
PYTHON = (re.compile(r"""["'](?:issue|pr)["']\s*,\s*["'](?:list|ls)["']"""), re.compile(r"\)"))
LIMIT = re.compile(r"--limit\b|-L\b")


def unlimited(text):
    """Line numbers (1-based) of list commands with no --limit."""
    bad = []
    for start, end in (SHELL, PYTHON):
        for m in start.finditer(text):
            e = end.search(text, m.end())
            if not LIMIT.search(text[m.end() : e.start() if e else len(text)]):
                bad.append(text.count("\n", 0, m.start()) + 1)
    return sorted(bad)


def scan(*roots):
    found = []
    for path in (p for root in roots for p in sorted(Path(root).rglob("*"))):  # roots in order
        if path.is_file():  # any file: a .sh or .json can run gh too
            for line in unlimited(path.read_text(errors="ignore")):
                found.append(f"{path}:{line}")
    return found


if __name__ == "__main__":
    bad = scan(*(sys.argv[1:] or ["plugins"]))
    for b in bad:
        print(f"{b}: gh issue/pr list without --limit (gh shows only 30)")
    sys.exit(1 if bad else 0)
