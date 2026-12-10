"""The test writer step: commit failing acceptance tests for one ticket, before any code."""

from ...core import STATUS_SCHEMA, STR, objects
from ...git.git_reads import changed_files
from ...git.which_tests import is_test
from ...kinds import StopKind
from ...stops import Reason
from ..agent_step import Step, made_commits, uncommitted
from ..brief import Brief

NO_TESTS = "no-tests"  # the test writer found no criterion a test can check

# its answer: a status and a message, where the status may also be NO_TESTS
STATUS = STATUS_SCHEMA["properties"]["status"]
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {
        **STATUS_SCHEMA["properties"],
        "status": {**STATUS, "enum": [*STATUS["enum"], NO_TESTS]},
        # and maybe the seams its tests import that don't exist yet: a new module or export,
        # for the implementer to create by moving the logic there (#445)
        "seams": objects(path=STR, export=STR, why=STR),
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


def seams(answer):
    """The seams the test writer's `answer` names (#445): each with a path, an export and why."""
    said = answer.get("seams")
    if not isinstance(said, list):
        return []
    keys = ("path", "export", "why")
    return [s for s in said if isinstance(s, dict) and all(str(s.get(k, "")).strip() for k in keys)]


def verify(ticket, before, answer):
    """The facts behind the test writer's answer, in the ticket's worktree, where HEAD was
    at `before`: a problem (a Reason), or None. Either way it leaves no change to a tracked
    file uncommitted; done means it committed tests, and only tests (#321). No tests is never
    believed: the script runs no test writer for a ticket whose every criterion is checked by
    hand, so one runs only when a criterion isn't (#321)."""
    wt = ticket.worktree
    problem = uncommitted(ticket, STEP.name)
    if problem:
        return problem
    files = changed_files(wt, before)
    if answer["status"] == NO_TESTS:
        return verify_no_tests(ticket, before, answer, files)
    if not made_commits(ticket, before):
        return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but made no commits")
    others = [f for f in files if not is_test(f)]
    if others:
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the {STEP.name} committed files that aren't tests: {', '.join(others)}",
        )
    return None


def verify_no_tests(ticket, before, answer, files):
    """The facts behind a no-tests answer, always a problem: commits the build would get
    unguarded, else a ticket with a criterion that isn't marked by hand."""
    if made_commits(ticket, before):
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the {STEP.name} said {NO_TESTS} but committed: {', '.join(files) or 'empty commits'}",
        )
    return Reason(
        STEP.stops_as,
        f"the {STEP.name} says blocked: it found nothing to test, but not every acceptance "
        f"criterion is marked by hand: {answer['message']}",
    )
