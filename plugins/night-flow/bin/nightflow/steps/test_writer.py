"""The test writer step: commit failing acceptance tests for one ticket, before any code."""

from ..agent_step import Brief
from ..agents import committed
from ..core import STATUS_SCHEMA, TEST_WRONG, handoff
from ..issues import all_by_hand
from ..kinds import Reason

ROLE = "tests"  # names its run: its run file, its board line, its model
NAME = "test writer"  # how a problem names it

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


def brief(n):
    """Ticket `n`'s test writer runs its skill on the ticket files the script already wrote."""
    return Brief(skill="tests", task="", handoffs={})


def verify(wt, before, answer):
    """The facts behind the test writer's answer, in the ticket's worktree `wt`, where HEAD was
    at `before`: a problem (a Reason), or None. Done means it committed tests; no tests is
    believed only for a ticket whose every criterion is checked by hand."""
    if answer["status"] == NO_TESTS:
        if all_by_hand((wt / handoff("ticket")).read_text()):
            return None
        return Reason(
            "question",
            "test writer says blocked: it found nothing to test, but not every acceptance "
            f"criterion is marked by hand: {answer['message']}",
        )
    if not committed(wt, before):
        return Reason("no-change", "the test writer said done but made no commits")
    return None
