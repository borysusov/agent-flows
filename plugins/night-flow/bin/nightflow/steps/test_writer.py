"""The test writer step: commit failing acceptance tests for one ticket, before any code."""

from .. import process
from ..agent_step import Step, made_commits
from ..brief import Brief
from ..core import STATUS_SCHEMA, TEST_WRONG
from ..kinds import StopKind
from ..protected_lines import changed_files, is_test
from ..stops import Reason
from ..text import cut

NO_TESTS = "no-tests"  # the test writer found no criterion a test can check

# its answer: a status and a message, where the status may also be NO_TESTS
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {
        **STATUS_SCHEMA["properties"],
        "status": {"type": "string", "enum": ["done", "question", "blocked", TEST_WRONG, NO_TESTS]},
    },
}

# its job is done with tests, or with none to write (never believed: its verify says why)
STEP = Step(
    run="tests",
    name="test writer",
    stops_as=StopKind.QUESTION,
    schema=SCHEMA,
    done=("done", NO_TESTS),
)


def brief(ticket):
    """The `ticket`'s test writer runs its skill on the ticket files the script already wrote."""
    return Brief("tests")


def verify(ticket, before, answer):
    """The facts behind the test writer's answer, in the ticket's worktree, where HEAD was
    at `before`: a problem (a Reason), or None. Either way it leaves no change to a tracked
    file uncommitted; done means it committed tests, and only tests (#321). No tests is never
    believed: the script runs no test writer for a ticket whose every criterion is checked by
    hand, so one runs only when a criterion isn't (#321)."""
    wt = ticket.worktree
    left = process.run("git", "status", "--porcelain", "--untracked-files=no", cwd=wt)
    if left:
        return Reason(
            StopKind.NO_CHANGE, f"the test writer left changes it didn't commit: {cut(left, 200)}"
        )
    files = changed_files(wt, before)
    if answer["status"] == NO_TESTS:
        return verify_no_tests(ticket, before, answer, files)
    if not made_commits(ticket, before):
        return Reason(StopKind.NO_CHANGE, "the test writer said done but made no commits")
    others = [f for f in files if not is_test(f)]
    if others:
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the test writer committed files that aren't tests: {', '.join(others)}",
        )
    return None


def verify_no_tests(ticket, before, answer, files):
    """The facts behind a no-tests answer, always a problem: commits the build would get
    unguarded, else a ticket with a criterion that isn't marked by hand."""
    if made_commits(ticket, before):
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the test writer said {NO_TESTS} but committed: {', '.join(files) or 'empty commits'}",
        )
    return Reason(
        StopKind.QUESTION,
        "test writer says blocked: it found nothing to test, but not every acceptance "
        f"criterion is marked by hand: {answer['message']}",
    )
