"""The rebase step: resolve the conflicts of one branch's rebase onto the night branch."""

from ..agent_step import Brief
from ..core import STATUS_SCHEMA
from ..process import run, try_run

ROLE = "rebase"  # names its run: its run file, its board line, its model
NAME = "rebase agent"  # how a problem names it
KIND = "rebase"  # the kind of a stop when its agent says it can't finish

SCHEMA = STATUS_SCHEMA  # its answer: a status and a message

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping


def brief(n, branch, onto):
    """The rebase agent for `n` (a ticket, or "night" for the night review's fix) runs its
    skill to rebase `branch` onto `onto`."""
    return Brief(skill="rebase", line=f"Rebase this branch ({branch}) onto {onto}.", handoffs={})


def tidy(wt):
    """Right after the agent, before any check: a rebase it left unfinished in `wt` is aborted,
    so the checks see the branch as it was and the next try starts clean."""
    for d in ("rebase-merge", "rebase-apply"):
        if (wt / run("git", "rev-parse", "--git-path", d, cwd=wt)).exists():
            try_run("git", "rebase", "--abort", cwd=wt)
            return


def verify(wt, before, answer):
    """The facts behind the rebase agent's answer: none to check here. Whether the branch now
    sits on the night branch decides another try, in the ship code."""
    return None
