"""Whether commits changed a test file's existing lines: removed or changed one, or inserted
a line inside its tests (#437, #452)."""

import difflib
import re

from .diff_text import hunks_of, really_removed
from .git_reads import git_diff, lines_at

# a decorator or attribute: above a definition it is part of a new test; alone it marks the
# test below it (@Disabled, [Ignore])
MARKER = re.compile(r"^\s*(@|\[|#\[)")
# the line that starts a whole new test, function or class (Python, JS/TS test calls, Go,
# Rust, Kotlin, Swift, JVM and .NET methods)
DEFINITION = re.compile(
    r"^\s*((async\s+)?def\s|class\s|func\s|fn\s|fun\s|function\s"
    r"|(it|test|describe|context|suite)(\.\w+)?\s*\("
    r"|((public|private|protected|internal)\s+)?(static\s+)?(async\s+)?(void|Task)\s)"
)
OPENER = re.compile(r"[{(\[:]\s*$|=>\s*$")  # a line whose block goes on below it


def changes_lines_at(wt, ref, since, name):
    """The commits `since..HEAD` change the lines file `name` had at commit `ref` (#437): they
    remove or change one, or insert lines among them, except a whole new test (#452). A line
    added after `ref` is not one of them, nor one they add back unchanged (git shows a last line
    with no newline at its end removed and re-added under an append)."""
    at_ref = lines_at(wt, ref, name)
    if not at_ref:
        return False
    old, before = set(at_ref), lines_at(wt, since, name)
    existing = existing_at(at_ref, before)
    diff = git_diff(wt, "-U0", "--no-renames", f"{since}..HEAD", "--", name)
    for start, count, added, removed in hunks_of(diff):
        gone = really_removed(added, removed)
        if any(line in old for line in gone):
            return True
        if not gone and inserts_into(
            before, existing, start, count, really_removed(removed, added)
        ):
            return True
    return False


def existing_at(at_ref, before):
    """The indices of the lines of `before` (a file's lines at a later commit) that it still has
    from `at_ref`, its lines at the earlier one."""
    matcher = difflib.SequenceMatcher(None, at_ref, before, False)
    return {j + k for _, j, n in matcher.get_matching_blocks() for k in range(n)}


def inserts_into(before, existing, start, count, lines):
    """The new `lines` of a hunk with nothing removed, at `start` (its old lines
    start..start+count-1, or after line `start` when count is 0) of the file `before`, go inside
    its `existing` lines (indices): between two of them, not after its last line, and not a
    whole new test (#452)."""
    if not any(line.strip() for line in lines):
        return False
    after = start + count if count else start + 1  # the old line just after the hunk, from 1
    if after > len(before) or after - 1 not in existing:
        return False
    if after - 2 - count >= 0 and after - 2 - count not in existing:
        return False  # right below a line added since: inside a newer test
    above = [line for line in before[: after - 1 - count] if line.strip()]
    return not new_test(lines, above[-1] if above else "", before[after - 1])


def new_test(lines, above, below):
    """The inserted `lines` are a whole new test, function or class: they start with its
    definition (any decorator or attribute above it), the line `above` them closes a block
    rather than opening one, and the line `below` them is no deeper than their start (not the
    rest of a test they cut in two)."""
    code = [line for line in lines if line.strip()]
    first = next((line for line in code if not MARKER.match(line)), "")
    return (
        bool(DEFINITION.match(first))
        and not OPENER.search(above)
        and indent(below) <= indent(code[0])
    )


def indent(line):
    """The width of `line`'s leading whitespace, or none for a blank line."""
    return len(line) - len(line.lstrip()) if line.strip() else 0
