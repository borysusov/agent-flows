#!/usr/bin/env python3
"""Fail if `gh issue list` / `gh pr list` appears without --limit (gh shows only 30).

Run: python3 .github/scripts/check_limit.py [dir]   (default: plugins)
"""

import re
import sys
from pathlib import Path

# `gh issue list` in prose/markdown, or "issue", "list" as call arguments in Python.
LIST = re.compile(r"""gh\s+(?:issue|pr)\s+list\b|["'](?:issue|pr)["']\s*,\s*["']list["']""")
# ponytail: the command ends at the first ")" or backtick; fine for our skills and
# the script's gh_json(...) calls, a heredoc or nested parens would need a real parser.
END = re.compile(r"[)`]")


def unlimited(text):
    """Line numbers (1-based) of list commands with no --limit."""
    bad = []
    for m in LIST.finditer(text):
        end = END.search(text, m.end())
        if "--limit" not in text[m.end() : end.start() if end else len(text)]:
            bad.append(text.count("\n", 0, m.start()) + 1)
    return bad


def scan(root):
    found = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and path.suffix in ("", ".md", ".py", ".json"):
            for line in unlimited(path.read_text(errors="ignore")):
                found.append(f"{path}:{line}")
    return found


if __name__ == "__main__":
    bad = scan(sys.argv[1] if len(sys.argv) > 1 else "plugins")
    for b in bad:
        print(f"{b}: gh issue/pr list without --limit (gh shows only 30)")
    sys.exit(1 if bad else 0)
