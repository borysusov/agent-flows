"""The ticket review step: find the problems in one ticket's change, before its push."""

import re

from .. import process
from ..agent_step import undo_rewrites
from ..brief import Brief
from ..core import REVIEW_SCHEMA
from ..kinds import StopKind
from ..stops import Reason
from ..worktrees import head

RUN = "ticket-review"  # names its run: its run file, its board line, its model
NAME = "ticket review"  # how a problem names it
KIND = StopKind.REVIEW  # the kind of a stop when its agent says it can't finish

SCHEMA = REVIEW_SCHEMA  # its answer: a status, a message and its findings

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

# right after its agent, before any check: what its test run rewrote is undone
tidy = undo_rewrites


def brief(ticket):
    """The `ticket`'s review runs its skill on the diff and the ticket files the script wrote."""
    return Brief(skill="ticket-review", line="", handoffs={})


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the ticket's worktree, where HEAD was at
    `before`: a problem (a Reason), or None. A review only reads the code, so a commit is a
    problem (what its test run rewrote, its tidy undid)."""
    if head(ticket.worktree) != before:
        return Reason(StopKind.REVIEW, f"the {NAME} committed; it may only read the code")
    return None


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


def partial(claim, answer):
    """Why the ticket is only partly done, as the script keeps it: the build's `claim`, unless
    the review's answer rejects it (#320). A review that doesn't say keeps the claim, so the
    issue stays open."""
    return "" if answer.get("partial") == "rejected" else claim
