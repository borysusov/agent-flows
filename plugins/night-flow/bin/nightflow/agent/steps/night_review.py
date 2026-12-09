"""The night review step: find the problems where the night's tickets meet, on the night branch."""

from ...core import NIGHT_REVIEW_SCHEMA
from ...kinds import StopKind
from ..agent_step import Step, read_only, undo_rewrites
from ..brief import Brief

# its answer: a status, a message, its findings and what it covered; what its test run rewrote
# is undone right after its agent
STEP = Step(
    run="night-review",
    name="night review",
    stops_as=StopKind.REVIEW,
    schema=NIGHT_REVIEW_SCHEMA,
    tidy=undo_rewrites,
)


def brief(ticket, date, setup_failed=""):
    """The night review runs its skill on the night of `date`, with the merged tickets and the
    spec the script already wrote; told when `setup` failed (`setup_failed`), so it reviews by
    reading the code."""
    failed = {"setup-failed": f"{setup_failed}\n"} if setup_failed else {}
    return Brief("review", handoffs=failed, on=date)


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the night branch's worktree, where HEAD
    was at `before`: a problem (a Reason), or None. A review only reads the code, so a commit
    is a problem."""
    return read_only(ticket, before, STEP)
