"""The ticket review step: find the problems in one ticket's change, before its push."""

from ..agent_step import Brief, untouched
from ..core import REVIEW_SCHEMA
from ..kinds import Reason
from ..process import run
from ..worktrees import head

ROLE = "ticket-review"  # names its run: its run file, its board line, its model
NAME = "ticket review"  # how a problem names it
KIND = "review"  # the kind of a stop when its agent says it can't finish

SCHEMA = REVIEW_SCHEMA  # its answer: a status, a message and its findings

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket):
    """The `ticket`'s review runs its skill on the diff and the ticket files the script wrote."""
    return Brief(skill="ticket-review", line="", handoffs={})


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the ticket's worktree, where HEAD was at
    `before`: a problem (a Reason), or None. A review only reads the code, so a commit is a
    problem; its test run may rewrite tracked files (a snapshot, a lockfile), which is undone
    here and is not one."""
    if head(ticket.worktree) != before:
        return Reason("review", f"the {NAME} committed; it may only read the code")
    run("git", "checkout", "--", ".", cwd=ticket.worktree)
    return None
