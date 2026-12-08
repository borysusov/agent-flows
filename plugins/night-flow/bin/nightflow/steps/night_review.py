"""The night review step: find the problems where the night's tickets meet, on the night branch."""

from ..agent_step import Step, undo_rewrites
from ..brief import Brief
from ..core import NIGHT_REVIEW_SCHEMA
from ..kinds import StopKind
from ..stops import Reason
from ..worktrees import head

# its answer: a status, a message, its findings and what it covered; what its test run rewrote
# is undone right after its agent
STEP = Step(
    run="night-review",
    name="night review",
    stops_as=StopKind.REVIEW,
    schema=NIGHT_REVIEW_SCHEMA,
    tidy=undo_rewrites,
)


def brief(ticket, date):
    """The night review runs its skill on the night of `date`, with the merged tickets and the
    spec the script already wrote."""
    return Brief("review", on=date)


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the night branch's worktree, where HEAD
    was at `before`: a problem (a Reason), or None. A review only reads the code, so a commit
    is a problem."""
    if head(ticket.worktree) != before:
        return Reason(StopKind.REVIEW, "the night review committed; it may only read the code")
    return None
