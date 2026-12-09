"""The build step: write and commit one ticket's code, on the test writer's tests."""

from ... import process
from ...core import STATUS_SCHEMA
from ...kinds import StopKind
from ...stops import Reason
from ..agent_step import Step, made_commits
from ..brief import Brief

# its answer: a status and a message, and maybe why the ticket is only partly done: its PR then
# closes nothing and the issue stays open after the merge (#251)
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {**STATUS_SCHEMA["properties"], "partial": {"type": "string"}},
}

STEP = Step(run="build", name="implementer", stops_as=StopKind.QUESTION, schema=SCHEMA)

# why no test writer ran, as its no-test-writer.md tells the implementer: tests off
# (WITH_TESTS_OFF), or every acceptance criterion by hand (ALL_BY_HAND, #321)
WITH_TESTS_OFF, ALL_BY_HAND = "tests-off", "by-hand"
# either way it adds a unit test for each new helper or piece of logic (#422)
LOGIC_TESTS = "Add a unit test for each new helper or piece of logic you write.\n"
NO_TEST_WRITER = {
    WITH_TESTS_OFF: "No test writer ran for this ticket: write its acceptance tests yourself "
    "first. " + LOGIC_TESTS,
    ALL_BY_HAND: "No test writer ran: every acceptance criterion is by hand, so no test can check "
    "it. Write no acceptance tests. " + LOGIC_TESTS,
}


def brief(ticket, no_test_writer=None):
    """The `ticket`'s implementer runs its skill on the ticket files the script already wrote;
    with `no_test_writer` (WITH_TESTS_OFF or ALL_BY_HAND) it is told why no test writer ran."""
    if not no_test_writer:
        return Brief("ticket")
    return Brief("ticket", handoffs={"no-test-writer": NO_TEST_WRITER[no_test_writer]})


def verify(ticket, before, answer):
    """The facts behind its answer: done means it committed code, and its commits change a
    file. Commits that undo each other leave an empty diff: nothing for the ticket review to
    read, so the ticket stops here, before it (#322)."""
    if not made_commits(ticket, before):
        return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but made no commits")
    if process.try_run("git", "diff", "--quiet", before, "HEAD", cwd=ticket.worktree).returncode:
        return None
    return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but its commits change no file")
