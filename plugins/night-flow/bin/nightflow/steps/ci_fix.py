"""The CI fix step: fix the required checks that stayed red on one branch, after their re-run."""

from ..agent_step import Step, changed_tests, made_commits
from ..brief import Brief
from ..core import handoff
from ..kinds import StopKind
from ..stops import Reason

STEP = Step(run="fix", name="fix agent", stops_as=StopKind.CI)


def brief(ticket, checks, log):
    """The fix agent on `ticket` (one ticket's, or the night review's fix) runs its skill on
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
    problem = changed_tests(ticket, before, STEP.name)
    if problem or made_commits(ticket, before):
        return problem
    return Reason(STEP.stops_as, f"the {STEP.name} said done but made no commits")
