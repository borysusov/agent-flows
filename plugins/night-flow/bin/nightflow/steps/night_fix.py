"""The night fix step: fix the night review's findings, on a branch from the night branch."""

from .. import process
from ..agent_step import Step, changed_tests, made_commits
from ..brief import Brief
from ..core import FIX_SCHEMA
from ..kinds import StopKind
from ..report import findings_md, verified
from ..stops import Reason

# its answer: a status, a message, and the findings it fixed and left
STEP = Step(run="fix", name="fix agent", stops_as=StopKind.QUESTION, schema=FIX_SCHEMA)


def brief(ticket, date, base, findings):
    """The night fix runs its skill on the night of `date`, with the review's `findings` of the
    night branch `base` numbered in a handoff."""
    return Brief("fix", handoffs={"findings": findings_md(base, findings)}, on=date)


def verify(ticket, before, answer):
    """The facts behind its answer: done means it committed a fix to merge, which changes no
    existing test and no CI workflow."""
    problem = changed_tests(ticket, before, STEP.name)
    if problem or made_commits(ticket, before):
        return problem
    return Reason(STEP.stops_as, f"the {STEP.name} said done but made no commits")


def fixed(ticket, before, answer, findings):
    """The findings (numbers) its answer says it fixed that the script sees a change for since
    `before` (#136): a fact for the PR body and the report, never a problem. The others are
    "not verified", never "fixed"."""
    changed = process.run("git", "diff", "--name-only", f"{before}..HEAD", cwd=ticket.worktree)
    return verified(findings, answer, changed.splitlines())
