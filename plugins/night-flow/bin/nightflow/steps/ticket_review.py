"""The ticket review step: find the problems in one ticket's change, before its push."""

import re

from ..agent_step import Brief, undo_rewrites
from ..core import REVIEW_SCHEMA
from ..stops import Reason
from ..worktrees import head

RUN = "ticket-review"  # names its run: its run file, its board line, its model
NAME = "ticket review"  # how a problem names it
KIND = "review"  # the kind of a stop when its agent says it can't finish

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
        return Reason("review", f"the {NAME} committed; it may only read the code")
    return None


# a `file:line` in a finding, as in `sum.js:4`; not part of a URL
POINTER = re.compile(r"(?<![\w/:.-])([\w.-][\w./-]*):(\d+)")


def located(wt, findings):
    """The `findings` whose every `file:line` is a real line in the worktree `wt`, and the others
    as (that pointer, the finding): a review's claim the script checks before a fix reads it
    (#320). A finding that names no line is kept."""
    kept, dropped = [], []
    for f in findings:
        bad = next((m.group(0) for m in POINTER.finditer(f) if not a_line(wt, *m.groups())), None)
        if bad:
            dropped.append((bad, f))
        else:
            kept.append(f)
    return kept, dropped


def a_line(wt, name, line):
    """Line `line` (a string of digits) is a line of the file `name` in `wt`."""
    path = wt / name
    if not path.is_file() or int(line) < 1:
        return False
    with open(path, "rb") as f:
        return sum(1 for _ in f) >= int(line)


def partial(claim, answer):
    """Why the ticket is only partly done, as the script keeps it: the build's `claim`, unless
    the review's answer rejects it (#320). A review that doesn't say keeps the claim, so the
    issue stays open."""
    return "" if answer.get("partial") == "rejected" else claim
