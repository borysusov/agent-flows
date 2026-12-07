"""The test writer step: commit failing acceptance tests for one ticket, before any code."""

from ..agent_step import Brief, committed, untouched
from ..core import STATUS_SCHEMA, TEST_WRONG, handoff
from ..issues import all_by_hand
from ..kinds import Reason
from ..process import run
from ..text import cut

ROLE = "tests"  # names its run: its run file, its board line, its model
NAME = "test writer"  # how a problem names it
KIND = "question"  # the kind of a stop when its agent says it can't finish

NO_TESTS = "no-tests"  # the test writer found no criterion a test can check

# its answer: a status and a message, where the status may also be NO_TESTS
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {
        **STATUS_SCHEMA["properties"],
        "status": {"type": "string", "enum": ["done", "question", "blocked", TEST_WRONG, NO_TESTS]},
    },
}

DONE = ("done", NO_TESTS)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket):
    """The `ticket`'s test writer runs its skill on the ticket files the script already wrote."""
    return Brief(skill="tests", line="", handoffs={})


def verify(ticket, before, answer):
    """The facts behind the test writer's answer, in the ticket's worktree, where HEAD was
    at `before`: a problem (a Reason), or None. Either way it leaves no change to a tracked
    file uncommitted; done means it committed tests; no tests is believed only for a ticket
    whose every criterion is checked by hand."""
    left = run("git", "status", "--porcelain", "--untracked-files=no", cwd=ticket.worktree)
    if left:
        return Reason("no-change", f"the {NAME} left changes it didn't commit: {cut(left, 200)}")
    if answer["status"] == NO_TESTS:
        if all_by_hand((ticket.worktree / handoff("ticket")).read_text()):
            return None
        return Reason(
            "question",
            f"{NAME} says blocked: it found nothing to test, but not every acceptance "
            f"criterion is marked by hand: {answer['message']}",
        )
    if not committed(ticket.worktree, before):
        return Reason("no-change", f"the {NAME} said done but made no commits")
    return None
