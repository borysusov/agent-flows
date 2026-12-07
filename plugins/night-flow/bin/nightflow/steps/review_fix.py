"""The review fix step: fix the ticket review's findings on one ticket's branch."""

from ..agent_step import Brief, untouched
from ..core import STATUS_SCHEMA, handoff

ROLE = "fix"  # names its run: its run file, its board line, its model
NAME = "fix agent"  # how a problem names it
KIND = "review"  # the kind of a stop when its agent says it can't finish

SCHEMA = STATUS_SCHEMA  # its answer: a status and a message

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket):
    """The `ticket`'s fix agent runs its skill on the findings the script wrote, and keeps the
    PR body true to the code."""
    return Brief(
        skill="review-fix",
        line=f"The findings are in {handoff('review-findings')}; the PR body is in "
        f"{handoff('pr')}.",
        handoffs={},
    )


def verify(ticket, before, answer):
    """The facts behind the fix agent's answer: none to check. It may commit nothing when it
    finds no finding right; a second review of the findings decides."""
    return None
