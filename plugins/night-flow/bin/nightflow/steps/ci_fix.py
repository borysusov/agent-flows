"""The CI fix step: fix the required checks that stayed red on one branch, after their re-run."""

from ..agent_step import Brief, committed, untouched
from ..core import STATUS_SCHEMA, handoff
from ..kinds import Reason

ROLE = "fix"  # names its run: its run file, its board line, its model
NAME = "fix agent"  # how a problem names it
KIND = "ci"  # the kind of a stop when its agent says it can't finish, or commits nothing

SCHEMA = STATUS_SCHEMA  # its answer: a status and a message

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket, checks, log):
    """The fix agent on `ticket` (one ticket's, or the night review's fix) runs its skill on
    the red `checks` (their names), with their failing `log` handed over."""
    return Brief(
        skill="ci-fix",
        line=f"Required CI checks ({checks}) failed on this branch, also after a re-run. "
        f"The failing logs are in {handoff('ci-log')}.",
        handoffs={"ci-log": log},
    )


def verify(ticket, before, answer):
    """The facts behind the fix agent's answer, in the branch's worktree, where HEAD was
    at `before`: a problem (a Reason), or None. Done means it committed a fix to push."""
    if not committed(ticket.worktree, before):
        return Reason(KIND, f"the {NAME} said done but made no commits")
    return None
