"""Docs that still name what a ticket's change removed from the code (#259)."""

import re

from .. import process

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")  # a word-like token of 4+ characters
DOCS = ("*.md", "*.mdx", "*.markdown")
CHANGELOG = re.compile(r"(^|/)CHANGELOG[^/]*$", re.I)  # a removed name there is history
MAX_HITS = 20  # few, so a big removal doesn't flood the review


def is_doc(path):
    return path.lower().endswith((".md", ".mdx", ".markdown"))


def removed_names(diff):
    """Names on the diff's removed code lines (not docs') that none of its added lines has."""
    gone, added, doc = set(), set(), False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            doc = is_doc(line.rsplit(" b/", 1)[-1])
        elif doc or line.startswith(("---", "+++")):
            continue
        elif line.startswith("-"):
            gone.update(NAME.findall(line))
        elif line.startswith("+"):
            added.update(NAME.findall(line))
    return gone - added


def grep(wt, names, paths, *flags):
    """`git grep` for the whole words `names` in the tracked `paths`; its output lines."""
    patterns = [a for name in sorted(names) for a in ("-e", name)]
    r = process.try_run("git", "grep", "-I", "-w", "-F", *flags, *patterns, "--", *paths, cwd=wt)
    return r.stdout.splitlines() if r.returncode == 0 else []


def stale_docs(wt, diff):
    """Markdown doc lines in the worktree `wt` that name a token `diff` removed and the repo's
    code no longer uses; the handoff text for the ticket review, or None."""
    names = removed_names(diff)
    if not names:
        return None
    names -= set(grep(wt, names, [f":(exclude){d}" for d in DOCS], "-o", "-h"))
    hits = []
    for line in grep(wt, names, DOCS, "-n"):
        path, num, text = line.split(":", 2)
        found = sorted(set(NAME.findall(text)) & names)
        if found and not CHANGELOG.search(path):
            named = ", ".join(f"`{f}`" for f in found)
            hits.append(f"- {path}:{num} names {named}: {text.strip()[:200]}\n")
    if not hits:
        return None
    more = len(hits) - MAX_HITS
    return (
        "# Docs that still name what this change removed\n\n"
        "This change removes these names from the code, and no code in the repo uses them any "
        "more, but these doc lines still do. Each line is a spec finding unless it is right as "
        "it is (an ordinary word, not the removed name).\n\n"
        + "".join(hits[:MAX_HITS])
        + (f"\n({more} more, not listed)\n" if more > 0 else "")
    )
