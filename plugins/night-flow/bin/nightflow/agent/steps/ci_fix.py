"""The CI fix step: fix the required checks that stayed red on one branch, after their re-run."""

from ...core import handoff
from ...kinds import StopKind
from ..agent_step import Step, committed_fix
from ..brief import Brief

STEP = Step(run="ci-fix", name="CI fix agent", stops_as=StopKind.CI)


def brief(ticket, checks, log):
    """The CI fix agent on `ticket` (one ticket's, or the night review's fix) runs its skill on
    the red `checks` (their names), with their failing `log` handed over."""
    return Brief(
        "ci-fix",
        line=f"Required CI checks ({checks}) failed on this branch, also after a re-run. "
        f"The failing logs are in {handoff('ci-log')}.",
        handoffs={"ci-log": log},
    )


def verify(ticket, before, answer):
    """The facts behind its answer: done means it committed a fix to push, which changes no
    existing test and no CI workflow."""
    return committed_fix(ticket, before, STEP)
