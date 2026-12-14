"""The night fix step: fix the night review's findings, on a branch from the night branch."""

from ...core import FIX_SCHEMA
from ...kinds import StopKind
from ...stops import Reason
from ...text import cut
from ..agent_step import Step, changed_tests, committed_fix, made_commits, uncommitted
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
    existing test and no CI workflow; or it committed nothing, left nothing uncommitted, and
    left findings to the owner (#512). Such a done with no commits is not settled here: verify
    doesn't see the review's findings, so the flow still runs left_all() on it, which stops it
    unless it left every one."""
    if answer.get("left") and not made_commits(ticket, before):
        return changed_tests(ticket, before, STEP.name) or uncommitted(ticket, STEP.name)
    return committed_fix(ticket, before, STEP)


def left_all(ticket, before, answer, findings):
    """The facts behind a done night fix that made no commits: it left every one of the
    review's `findings` to the owner (#512), so nothing is said fixed without a change. None
    when it made commits (its fix goes to merge) or left them all; else the no-commits
    Reason, of its stops_as."""
    if made_commits(ticket, before):
        return None
    left = {x["finding"] for x in answer.get("left") or []}
    if left >= set(range(1, len(findings) + 1)):
        return None
    return Reason(STEP.stops_as, f"the {STEP.name} said done but made no commits")


def owner_reason(answer):
    """Why a night fix that left every finding to the owner left them, in a few words: each
    finding's `why`, then its merge danger (#512)."""
    whys = "; ".join(str(x["why"]).strip() for x in answer.get("left") or [])
    danger = str(answer.get("danger") or "").strip()
    return cut(whys + (f" (danger: {danger})" if danger else ""), 300)
