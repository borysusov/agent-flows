"""The night review step: find the problems where the night's tickets meet, on the night branch."""

from ..agent_step import Brief
from ..core import NIGHT_REVIEW_SCHEMA
from ..kinds import Reason
from ..process import run
from ..worktrees import head

ROLE = "night-review"  # names its run: its run file, its board line, its model
NAME = "night review"  # how a problem names it
KIND = "review"  # the kind of a stop when its agent says it can't finish, or commits

SCHEMA = NIGHT_REVIEW_SCHEMA  # its answer: a status, a message, its findings and what it covered

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping


def brief(n, date):
    """The night review runs its skill on the night of `date`, with the merged tickets and the
    spec the script already wrote."""
    return Brief(skill="review", line="", handoffs={}, on=date)


def tidy(wt):
    """Right after the agent, before any check: what its test run rewrote in the tracked files
    of `wt` (a snapshot, a lockfile) is undone, so the fix starts from the night branch. A
    commit stays: verify sees it."""
    run("git", "checkout", "--", ".", cwd=wt)


def verify(wt, before, answer):
    """The facts behind the review's answer, in the night branch's worktree `wt`, where HEAD
    was at `before`: a problem (a Reason), or None. A review only reads the code, so a commit
    is a problem."""
    if head(wt) != before:
        return Reason(KIND, f"the {NAME} committed; it may only read the code")
    return None
