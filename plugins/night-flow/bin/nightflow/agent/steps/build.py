"""The build step: write and commit one ticket's code, on the test writer's tests."""

from ... import process
from ...core import INT, STR, objects, with_fields
from ...kinds import StopKind
from ...stops import Reason
from ..agent_step import Step, made_commits, uncommitted
from ..brief import Brief

# its answer: a status and a message, and maybe why the ticket is only partly done: its PR then
# closes nothing and the issue stays open after the merge (#251); and its check record: each
# check it ran, its exit code and the tail of its output, which the ticket review reads instead
# of running them again (#424)
SCHEMA = with_fields(checks=objects(command=STR, exit=INT, tail=STR))
SCHEMA["properties"]["partial"] = {"type": "string"}
# and maybe the choices it made that the ticket didn't settle, for the night PR (#440)
SCHEMA["properties"]["decisions"] = {"type": "array", "items": {"type": "string"}}

STEP = Step(run="build", name="implementer", stops_as=StopKind.QUESTION, schema=SCHEMA)

# why no test writer's tests, as its no-test-writer.md tells the implementer: tests off
# (WITH_TESTS_OFF), every acceptance criterion by hand (ALL_BY_HAND, #321), or committed tests
# cover each one, as the test writer said and the script checked (COVERED, #514)
WITH_TESTS_OFF, ALL_BY_HAND, COVERED = "tests-off", "by-hand", "covered"
# either way it adds a unit test for each new helper or piece of logic (#422)
LOGIC_TESTS = "Add a unit test for each new helper or piece of logic you write.\n"
NO_TEST_WRITER = {
    WITH_TESTS_OFF: "No test writer ran for this ticket: write its acceptance tests yourself "
    "first. " + LOGIC_TESTS,
    ALL_BY_HAND: "No test writer ran: every acceptance criterion is by hand, so no test can check "
    "it. Write no acceptance tests. " + LOGIC_TESTS,
    COVERED: "The test writer wrote no tests: the committed tests below cover each acceptance "
    "criterion. Keep them passing and unchanged, and write no copies of them. " + LOGIC_TESTS,
}


# the seams the test writer's tests import that don't exist yet, as its seams.md tells the
# implementer (#445)
SEAMS = (
    "# Seams to create\n\n"
    "The test writer's tests import these, and they don't exist yet. Create each one: move the "
    "logic there and make its original caller import it, so the tests pass through it; don't "
    "duplicate the logic.\n\n"
)


def brief(ticket, no_test_writer=None, seams=(), covered=()):
    """The `ticket`'s implementer runs its skill on the ticket files the script already wrote;
    with `no_test_writer` (WITH_TESTS_OFF, ALL_BY_HAND or COVERED) it is told why it has no test
    writer's tests, and with COVERED which committed tests `covered` names for each criterion
    (#514); with `seams` (the test writer's, #445) which ones to create."""
    handoffs = {}
    if no_test_writer:
        handoffs["no-test-writer"] = NO_TEST_WRITER[no_test_writer] + "".join(
            f"\n- {c['criterion']}: {', '.join(c['tests'])}" for c in covered
        )
    if seams:
        handoffs["seams"] = SEAMS + "".join(
            f"- `{s['export']}` in `{s['path']}`: {s['why']}\n" for s in seams
        )
    return Brief("ticket", handoffs=handoffs)


def check_record(answer):
    """The check record in the build's `answer` (#424): its checks that name a command."""
    checks = answer.get("checks")
    if not isinstance(checks, list):
        return []
    return [c for c in checks if isinstance(c, dict) and str(c.get("command", "")).strip()]


def decisions(answer):
    """The choices the build's `answer` says it made that the ticket didn't settle (#440)."""
    said = answer.get("decisions")
    if not isinstance(said, list):
        return []
    return [str(x).strip() for x in said if str(x).strip()]


def verify(ticket, before, answer):
    """The facts behind a done build that made no commit of its own, which may be right: on a
    ticket that only asks for a test, the test writer's tests may already pass on the code as
    it is (#505). Then it left no change uncommitted (the ticket review's tidy would undo it),
    and its check record holds a check, every one passing. What the ticket's branch holds once
    the build is done, changes() checks. A no-change Reason, or None."""
    if made_commits(ticket, before):
        return None
    problem = uncommitted(ticket, STEP.name)
    if problem:
        return problem
    checks = check_record(answer)
    if checks and all(c.get("exit") == 0 for c in checks):
        return None
    return Reason(
        StopKind.NO_CHANGE, f"the {STEP.name} said done with no code and no passing check"
    )


def changes(ticket, start):
    """The facts behind a done build: the ticket's branch has commits since `start`, where its
    work began (the test writer's count too, #505), and they change a file. An empty diff
    leaves nothing for the ticket review to read, so the ticket stops here, before it (#322).
    A no-change Reason, or None."""
    if not made_commits(ticket, start):
        return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but made no commits")
    if process.try_run("git", "diff", "--quiet", start, "HEAD", cwd=ticket.worktree).returncode:
        return None
    return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but its commits change no file")
