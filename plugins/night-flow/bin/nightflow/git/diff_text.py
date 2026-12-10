"""Reading `git diff`'s text: its files and hunks, and the lines each one adds and removes."""

import re
from collections import Counter

HEADER = "diff --git "


def path_of(header):
    """The path a `diff --git a/<path> b/<path>` line names: its two halves when they match (a
    path with " b/" in it too), else the part after the last " b/" (a rename)."""
    rest = header[len(HEADER) :]
    half = (len(rest) - 1) // 2
    old, new = rest[:half], rest[half + 1 :]
    if old.startswith("a/") and new.startswith("b/") and old[2:] == new[2:]:
        return new[2:]
    return rest.rsplit(" b/", 1)[-1]


def files_of(diff):
    """The `diff` (git diff's text, its prefixes a/ and b/) per file: [(path, new, deleted,
    added lines, removed lines)], each line without its +/-. A file's header ends at its first
    hunk, so a content line such as "-- a comment" is a line, not a header (#484 L3)."""
    files, header = [], False
    for line in diff.splitlines():
        if line.startswith(HEADER):
            files.append([path_of(line), False, False, [], []])
            header = True
        elif not files:
            continue
        elif header:
            files[-1][1] |= line.startswith("new file mode")
            files[-1][2] |= line.startswith("deleted file mode")
            header = not line.startswith("@@")
        elif line.startswith("+"):
            files[-1][3].append(line[1:])
        elif line.startswith("-"):
            files[-1][4].append(line[1:])
    return files


def really_removed(added, removed):
    """The `removed` lines the diff doesn't add back unchanged: a last line re-added under a new
    one (it had no newline at its end) or a line the diff only moved is no change (#452)."""
    return list((Counter(removed) - Counter(added)).elements())


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def hunks_of(diff):
    """The hunks of a one-file `diff`: [(old start, old line count, added lines, removed
    lines)], each line without its +/-; with a count of 0, the lines go after the old start."""
    hunks = []
    for line in diff.splitlines():
        m = HUNK.match(line)
        if m:
            hunks.append((int(m.group(1)), int(m.group(2) or 1), [], []))
        elif hunks and line.startswith("+"):
            hunks[-1][2].append(line[1:])
        elif hunks and line.startswith("-"):
            hunks[-1][3].append(line[1:])
    return hunks
