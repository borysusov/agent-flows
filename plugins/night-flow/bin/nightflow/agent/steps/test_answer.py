"""The test answer step: the test writer fixes or defends its tests after an agent says one is
wrong (#373)."""

from ...core import STATUS_SCHEMA, handoff
from ...git.git_reads import changed_files
from ...git.which_tests import is_test
from ...kinds import StopKind
from ...stops import Reason
from ..agent_step import Step, made_commits, uncommitted
from ..brief import Brief

TEST_RIGHT = "test-right"  # the test writer says its test is right, and why

# its answer: a status and a message, where done means it fixed its test and TEST_RIGHT that it
# stands by it
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {
        **STATUS_SCHEMA["properties"],
        "status": {"type": "string", "enum": ["done", "question", "blocked", TEST_RIGHT]},
    },
}

STEP = Step(
    run="tests",
    name="test writer",
    stops_as=StopKind.QUESTION,
    schema=SCHEMA,
    done=("done", TEST_RIGHT),
)


def brief(ticket, complaint):
    """The `ticket`'s test writer runs its skill in fix mode on the `complaint`: an agent's word
    that one of its tests is wrong."""
    return Brief(
        "tests",
        line=f"Fix mode: an agent says one of your tests is wrong, in {handoff('test-wrong')}. "
        "Follow the skill's fix mode section.",
        handoffs={"test-wrong": f"{complaint}\n"},
    )


def verify(ticket, before, answer):
    """The facts behind its answer, where HEAD was at `before`: done means it committed a fix
    that changes tests only; TEST_RIGHT that it committed nothing. Either way it leaves no
    change to a tracked file uncommitted."""
    problem = uncommitted(ticket, STEP.name)
    if problem:
        return problem
    files = changed_files(ticket.worktree, before)
    if answer["status"] == TEST_RIGHT:
        if made_commits(ticket, before):
            return Reason(
                StopKind.TESTS_CHANGED,
                f"the {STEP.name} said its test is right but committed: "
                f"{', '.join(files) or 'empty commits'}",
            )
        return None
    if not made_commits(ticket, before):
        return Reason(
            StopKind.NO_CHANGE, f"the {STEP.name} said it fixed its test but made no commits"
        )
    others = [f for f in files if not is_test(f)]
    if others:
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the {STEP.name} committed files that aren't tests: {', '.join(others)}",
        )
    return None
