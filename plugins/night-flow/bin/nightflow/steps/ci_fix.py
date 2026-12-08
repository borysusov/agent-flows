"""The CI fix step: fix the required checks that stayed red on one branch, after their re-run."""

from ..agent_step import done_means_committed, keeps_tests, untouched
from ..brief import Brief
from ..core import STATUS_SCHEMA, handoff
from ..kinds import StopKind

RUN = "fix"  # names its run: its run file, its board line, its model
NAME = "fix agent"  # how a problem names it
KIND = StopKind.CI  # the kind of a stop when its agent says it can't finish, or commits nothing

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


# the facts behind its answer: done means it committed a fix to push, which changes no existing
# test and no CI workflow
verify = keeps_tests(NAME, done_means_committed(KIND, NAME))
