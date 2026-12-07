"""The night review step: find the problems where the night's tickets meet, on the night branch."""

from ..agent_step import Brief, untouched
from ..core import NIGHT_REVIEW_SCHEMA
from ..kinds import Reason
from ..process import run
from ..worktrees import head

ROLE = "night-review"  # names its run: its run file, its board line, its model
NAME = "night review"  # how a problem names it
KIND = "review"  # the kind of a stop when its agent says it can't finish

SCHEMA = NIGHT_REVIEW_SCHEMA  # its answer: a status, a message, its findings and what it covered

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(n, date):
    """The night review runs its skill on the night of `date`, with the merged tickets and the
    spec the script already wrote."""
    return Brief(skill="review", line="", handoffs={}, on=date)


def verify(wt, before, answer):
    """The facts behind the review's answer, in the night branch's worktree `wt`, where HEAD
    was at `before`: a problem (a Reason), or None. A review only reads the code, so a commit
    is a problem; its test run may rewrite tracked files (a snapshot, a lockfile), which is
    undone here and is not one."""
    if head(wt) != before:
        return Reason(KIND, f"the {NAME} committed; it may only read the code")
    run("git", "checkout", "--", ".", cwd=wt)
    return None
