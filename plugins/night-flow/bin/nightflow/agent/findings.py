"""A review's findings, as the script checks them: where a finding points (a ticket review's
or the night review's, before a fix reads it), which ones a night fix really fixed, and the
numbered list a fix agent and a stop reason show."""

import re

from .. import process

# a `file:line` in a finding, as in `sum.js:4`; not part of a URL
POINTER = re.compile(r"(?<![\w/:.-])([\w.-][\w./-]*):(\d+)")


def located(wt, findings):
    """The `findings` whose every `file:line` is a real line in the worktree `wt`, and the others
    as (that pointer, the finding): a review's claim the script checks before a fix reads it
    (#320). Only a pointer at a file is a claim (pointed()); a finding with none is kept."""
    kept, dropped, files = [], [], TrackedFiles(wt)
    for f in findings:
        claims = [
            (m.group(0), pointed(wt, files, m.group(1)), m.group(2)) for m in POINTER.finditer(f)
        ]
        bad = next((p for p, path, line in claims if path and not a_line(path, line)), None)
        if bad:
            dropped.append((bad, f))
        else:
            kept.append(f)
    return kept, dropped


class TrackedFiles:
    """The files git tracks in a worktree, read the first time they are asked for; none outside
    a repo."""

    def __init__(self, wt):
        self.wt, self.names = wt, None

    def named(self, name):
        """The tracked paths whose file is called `name`."""
        if self.names is None:
            r = process.try_run("git", "ls-files", cwd=self.wt)
            self.names = r.stdout.split("\n") if r.returncode == 0 else []
        return [t for t in self.names if t.rsplit("/", 1)[-1] == name]


def pointed(wt, files, name):
    """The file `name` points at in `wt`, or None when it is no pointer: a name with a `/` is
    always a claim, a bare one only when it names a file at the top or the one tracked file so
    called. `12:30`, `example.com:443` and a name two files share are no claim to check."""
    if "/" in name or (wt / name).is_file():
        return wt / name
    same = files.named(name)
    return wt / same[0] if len(same) == 1 else None


def a_line(path, line):
    """Line `line` (a string of digits) is a line of the file at `path`."""
    if not path.is_file() or int(line) < 1:
        return False
    with open(path, "rb") as f:
        return sum(1 for _ in f) >= int(line)


def verified(findings, out, changed):
    """The findings (numbers) the night fix agent said it fixed and the script sees a change for: a
    file the fix commits changed is the one the agent named for it, or is named in the finding
    itself (#136). The others are "not verified", never "fixed"."""
    left = {x["finding"] for x in out.get("left") or []}
    named = {x["finding"]: x.get("file", "") for x in out.get("fixed") or []}
    out_ = []
    for i, f in enumerate(findings, 1):
        if i in left:
            continue
        own = named.get(i, "").split(":")[0].strip()
        if (own and own in changed) or any(c in f for c in changed):
            out_.append(i)
    return out_


def fixed(ticket, before, answer, findings):
    """The findings (numbers) the night fix's `answer` says it fixed that the script sees a
    change for in `ticket`'s worktree since `before` (#136): a fact for the PR body and the
    report, never a problem. The others are "not verified", never "fixed"."""
    changed = process.run("git", "diff", "--name-only", f"{before}..HEAD", cwd=ticket.worktree)
    return verified(findings, answer, changed.splitlines())


def findings_md(what, findings):
    """The numbered findings file a fix agent reads."""
    lines = numbered(findings, "\n")
    return f"# Review findings for {what}\n\n{lines}\n"


def numbered(findings, sep=" "):
    """Findings numbered, each on one line, joined by `sep`: a space for a stop reason (one
    report line), a newline for a findings file."""
    return sep.join(f"{i}. {' '.join(f.split())}" for i, f in enumerate(findings, 1))
