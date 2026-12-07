"""The night fix step: fix the night review's findings, on a branch from the night branch."""

from ..agent_step import Brief, committed, untouched
from ..core import FIX_SCHEMA
from ..kinds import Reason
from ..protected_lines import protected_md
from ..report import findings_md

ROLE = "fix"  # names its run: its run file, its board line, its model
NAME = "fix agent"  # how a problem names it
KIND = "question"  # the kind of a stop when its agent says it can't finish, or commits nothing

SCHEMA = FIX_SCHEMA  # its answer: a status, a message, and the findings it fixed and left

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket, date, base, findings, tests):
    """The night fix runs its skill on the night of `date`, with the review's `findings` of the
    night branch `base` numbered in a handoff, and the test writers' lines of tonight's tickets
    (`tests`), if any, that it may not change."""
    handoffs = {"findings": findings_md(base, findings)}
    if tests:
        handoffs["protected-tests"] = protected_md(tests)
    return Brief(skill="fix", line="", handoffs=handoffs, on=date)


def verify(ticket, before, answer):
    """The facts behind the fix agent's answer, in its branch's worktree, where HEAD was
    at `before`: a problem (a Reason), or None. Done means it committed a fix to ship."""
    if not committed(ticket.worktree, before):
        return Reason(KIND, f"the {NAME} said done but made no commits")
    return None
