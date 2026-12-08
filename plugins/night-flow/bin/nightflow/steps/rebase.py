"""The rebase step: resolve the conflicts of one branch's rebase onto the night branch."""

from .. import process
from ..agent_step import Brief
from ..core import STATUS_SCHEMA

RUN = "rebase"  # names its run: its run file, its board line, its model
NAME = "rebase agent"  # how a problem names it
KIND = "rebase"  # the kind of a stop when its agent says it can't finish

SCHEMA = STATUS_SCHEMA  # its answer: a status and a message

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping


def brief(ticket, onto, conflicts):
    """The rebase agent on `ticket` (one ticket's, or the night review's fix) runs its skill on
    the rebase onto `onto` the script started, which stopped on the `conflicts` (file names)."""
    line = (
        f"night-flow started rebasing this branch ({ticket.branch}) onto {onto}; it stopped "
        f"on conflicts in: {', '.join(conflicts) or 'files git did not list'}."
    )
    return Brief(skill="rebase", line=line, handoffs={})


def tidy(ticket):
    """Right after the agent, before any check: a rebase it left unfinished in the ticket's
    worktree is aborted, so the checks see the branch as it was and the next try starts clean."""
    wt = ticket.worktree
    for d in ("rebase-merge", "rebase-apply"):
        if (wt / process.run("git", "rev-parse", "--git-path", d, cwd=wt)).exists():
            process.try_run("git", "rebase", "--abort", cwd=wt)
            return


def verify(ticket, before, answer):
    """The facts behind the rebase agent's answer: none to check here. Whether the branch now
    sits on the night branch decides another try, in the ship code."""
    return None
