"""The review fix step: fix the ticket review's findings on one ticket's branch."""

from ..agent_step import Step, changed_tests
from ..brief import Brief
from ..core import handoff
from ..kinds import StopKind

STEP = Step(run="review-fix", name="review fix agent", stops_as=StopKind.REVIEW)


def brief(ticket):
    """The `ticket`'s review fix agent runs its skill on the findings the script wrote, and keeps
    the PR body true to the code."""
    return Brief(
        "review-fix",
        line=f"The findings are in {handoff('review-findings')}; the PR body is in "
        f"{handoff('pr')}.",
    )


def verify(ticket, before, answer):
    """The facts behind its answer: its commits change no existing test and no CI workflow. It
    may commit nothing when it finds no finding right; a second review of the findings
    decides."""
    return changed_tests(ticket, before, STEP.name)
