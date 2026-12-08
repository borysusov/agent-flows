"""The ticket review step: find the problems in one ticket's change, before its push."""

from ..agent_step import Step, read_only, undo_rewrites
from ..brief import Brief
from ..core import REVIEW_SCHEMA
from ..kinds import StopKind

# its answer: a status, a message and its findings; what its test run rewrote is undone right
# after its agent
STEP = Step(
    run="ticket-review",
    name="ticket review",
    stops_as=StopKind.REVIEW,
    schema=REVIEW_SCHEMA,
    tidy=undo_rewrites,
)


def brief(ticket):
    """The `ticket`'s review runs its skill on the diff and the ticket files the script wrote."""
    return Brief("ticket-review")


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the ticket's worktree, where HEAD was at
    `before`: a problem (a Reason), or None. A review only reads the code, so a commit is a
    problem (what its test run rewrote, its tidy undid)."""
    return read_only(ticket, before, STEP)


def partial(claim, answer):
    """Why the ticket is only partly done, as the script keeps it: the build's `claim`, unless
    the review's answer rejects it (#320). A review that doesn't say keeps the claim, so the
    issue stays open."""
    return "" if answer.get("partial") == "rejected" else claim
