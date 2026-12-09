"""The ticket review step: find the problems in one ticket's change, before its push."""

from ...core import REVIEW_SCHEMA
from ...kinds import StopKind
from ..agent_step import Step, read_only, undo_rewrites
from ..brief import Brief
from ..findings import findings_md

# its answer: a status, a message and its findings; what its test run rewrote is undone right
# after its agent
STEP = Step(
    run="ticket-review",
    name="ticket review",
    stops_as=StopKind.REVIEW,
    schema=REVIEW_SCHEMA,
    tidy=undo_rewrites,
)


def brief(ticket, diff, stale="", partial="", findings=None):
    """The `ticket`'s review runs its skill on its `diff` and the ticket files the script wrote,
    with the doc lines that still name what the diff removed (`stale`), the build's claim that
    the ticket is only `partial`ly done, if any; and on its second look, the `findings` (a
    list) whose every one it checks again, and only those."""
    claim = f"The implementer says the ticket is only partly done: {partial}\n"
    return Brief(
        "ticket-review",
        handoffs={
            "diff": diff + "\n",
            "stale-docs": stale or None,
            "partial": claim if partial else None,
            "review-findings": findings_md(f"#{ticket.number}", findings) if findings else None,
        },
    )


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the ticket's worktree, where HEAD was at
    `before`: a problem (a Reason), or None. A review only reads the code, so a commit is a
    problem (what its test run rewrote, its tidy undid)."""
    return read_only(ticket, before, STEP)
