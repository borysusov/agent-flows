"""Docs that still name what a ticket's change removed from the code (#259)."""

import re
import tempfile
from pathlib import Path

from .. import process
from .diff_text import files_of

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")  # a word-like token of 4+ characters
DOCS = ("*.md", "*.mdx", "*.markdown")
CHANGELOG = re.compile(r"(^|/)CHANGELOG[^/]*$", re.I)  # a removed name there is history
MAX_HITS = 20  # few, so a big removal doesn't flood the review
MAX_NAMES = 10_000  # a removal this big is a regenerated file: grep the first ones (#477)
# a lockfile or a generated file (minified, a source map, generated protobuf code)
GENERATED = re.compile(
    r"(^|/)([^/]+\.lock|package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|go\.sum"
    r"|[^/]+\.min\.\w+|[^/]+\.map|[^/]+\.pb\.go|[^/]+_pb2\.pyi?)$",
    re.I,
)


def is_doc(path):
    return path.lower().endswith((".md", ".mdx", ".markdown"))


def is_generated(path):
    """A lockfile or a generated file, by its path: its tokens are hashes and minified code,
    no names a doc could hold (#477)."""
    return bool(GENERATED.search(path))


def removed_names(diff):
    """Names on the diff's removed code lines (not docs', lockfiles' or generated files') that
    none of its added lines has: the first MAX_NAMES of them, by name."""
    gone, added = set(), set()
    for path, _, _, plus, minus in files_of(diff):
        if is_doc(path) or is_generated(path):
            continue
        for line in minus:
            gone.update(NAME.findall(line))
        for line in plus:
            added.update(NAME.findall(line))
    return set(sorted(gone - added)[:MAX_NAMES])


def grep(wt, names, paths, *flags):
    """`git grep` for the whole words `names` in the tracked `paths`; its output lines. The
    names go in a file (-f): one -e each could pass the command line's limit (#477)."""
    with tempfile.TemporaryDirectory() as tmp:
        patterns = Path(tmp) / "names"
        patterns.write_text("".join(f"{name}\n" for name in sorted(names)))
        r = process.try_run(
            "git", "grep", "-I", "-w", "-F", *flags, "-f", str(patterns), "--", *paths, cwd=wt
        )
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
