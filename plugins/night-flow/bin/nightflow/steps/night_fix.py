"""The night fix step: fix the night review's findings, on a branch from the night branch."""

from .. import process
from ..agent_step import done_means_committed, keeps_tests, untouched
from ..brief import Brief
from ..core import FIX_SCHEMA
from ..kinds import StopKind
from ..report import findings_md, verified

RUN = "fix"  # names its run: its run file, its board line, its model
NAME = "fix agent"  # how a problem names it
KIND = (
    StopKind.QUESTION
)  # the kind of a stop when its agent says it can't finish, or commits nothing

SCHEMA = FIX_SCHEMA  # its answer: a status, a message, and the findings it fixed and left

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket, date, base, findings):
    """The night fix runs its skill on the night of `date`, with the review's `findings` of the
    night branch `base` numbered in a handoff."""
    return Brief(skill="fix", line="", handoffs={"findings": findings_md(base, findings)}, on=date)


# the facts behind its answer: done means it committed a fix to merge, which changes no existing
# test and no CI workflow
verify = keeps_tests(NAME, done_means_committed(KIND, NAME))


def fixed(ticket, before, answer, findings):
    """The findings (numbers) its answer says it fixed that the script sees a change for since
    `before` (#136): a fact for the PR body and the report, never a problem. The others are
    "not verified", never "fixed"."""
    changed = process.run("git", "diff", "--name-only", f"{before}..HEAD", cwd=ticket.worktree)
    return verified(findings, answer, changed.splitlines())
