"""The ticket review step: find the problems in one ticket's change, before its push."""

import re

from ...core import REVIEW_SCHEMA
from ...git.git_reads import lines_at
from ...git.red_flags import red_flags, red_flags_md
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


# how much of a check's output the record keeps: its last lines say how it ended
TAIL = 600


def brief(ticket, diff, stale="", partial="", findings=None, checks=()):
    """The `ticket`'s review runs its skill on its `diff` and the ticket files the script wrote,
    with the doc lines that still name what the diff removed (`stale`), the build's claim that
    the ticket is only `partial`ly done, if any, the diff's red flags (#420) and the `checks`
    the implementer ran (#424); and on its second look, the `findings` (a list) whose every one
    it checks again, and only those."""
    claim = f"The implementer says the ticket is only partly done: {partial}\n"
    return Brief(
        "ticket-review",
        handoffs={
            "diff": diff + "\n",
            "stale-docs": stale or None,
            "partial": claim if partial else None,
            "review-findings": findings_md(f"#{ticket.number}", findings) if findings else None,
            "red-flags": red_flags_md(flags(ticket, diff)),
            "checks": checks_md(checks),
        },
    )


def flags(ticket, diff):
    """The red flags in `ticket`'s `diff` (#420), each test read against what it was at the
    ticket's start, the night start tag: a test an earlier ticket of the night added is named
    as that, not as an existing one (#437). With no ticket or start, every test is existing."""
    if ticket is None or not ticket.start:
        return red_flags(diff)
    return red_flags(diff, lambda path: lines_at(ticket.worktree, ticket.start, path))


def checks_md(checks):
    """The handoff text of the implementer's check record (#424): each check's command, exit
    code and output tail; None when it recorded none."""
    if not checks:
        return None
    return "# Checks the implementer ran\n\n" + "".join(
        f"## `{c.get('command', '?')}`: exit {c.get('exit', '?')}\n\n```\n"
        f"{str(c.get('tail', '')).strip()[-TAIL:]}\n```\n\n"
        for c in checks
    )


def unexplained(flags, answer):
    """The red `flags` (#420) the review's `answer` gives no reason for in its redFlags: a flag
    it skipped, or one whose why is blank."""
    said = {
        x.get("flag")
        for x in answer.get("redFlags") or []
        if isinstance(x, dict) and str(x.get("why", "")).strip()
    }
    return [flag for i, flag in enumerate(flags, 1) if i not in said]


# a red flag's why that makes it a finding, as the skill asks, not a reason: one that names a
# finding by its number ("finding 2", "see findings 2, 3", "finding #2") or is "finding" alone
AS_FINDING = re.compile(r"\bfindings?\s*(?::|no\.)?\s*#?\d|^finding\b", re.I)


def accepted(flags, answer):
    """The red `flags` the review's `answer` gives a reason for, each as {flag, why}: the
    ones it accepted, for the night PR's risks (#440). One it made a finding is no risk the
    review accepted (#484 L6)."""
    out = []
    for x in answer.get("redFlags") or []:
        i = x.get("flag") if isinstance(x, dict) else None
        why = str(x.get("why", "")).strip() if isinstance(x, dict) else ""
        if isinstance(i, int) and 1 <= i <= len(flags) and why and not AS_FINDING.search(why):
            out.append({"flag": flags[i - 1], "why": why})
    return out


def verify(ticket, before, answer):
    """The facts behind the review's answer, in the ticket's worktree, where HEAD was at
    `before`: a problem (a Reason), or None. A review only reads the code, so a commit is a
    problem (what its test run rewrote, its tidy undid)."""
    return read_only(ticket, before, STEP)
