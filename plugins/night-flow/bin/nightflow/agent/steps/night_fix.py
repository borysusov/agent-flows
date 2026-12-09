"""The night fix step: fix the night review's findings, on a branch from the night branch."""

from ...core import FIX_SCHEMA
from ...kinds import StopKind
from ..agent_step import Step, committed_fix
from ..brief import Brief
from ..findings import findings_md

# its answer: a status, a message, and the findings it fixed and left
STEP = Step(run="night-fix", name="night fix agent", stops_as=StopKind.QUESTION, schema=FIX_SCHEMA)


def brief(ticket, date, base, findings):
    """The night fix runs its skill on the night of `date`, with the review's `findings` of the
    night branch `base` numbered in a handoff."""
    return Brief("fix", handoffs={"findings": findings_md(base, findings)}, on=date)


def verify(ticket, before, answer):
    """The facts behind its answer: done means it committed a fix to merge, which changes no
    existing test and no CI workflow."""
    return committed_fix(ticket, before, STEP)
