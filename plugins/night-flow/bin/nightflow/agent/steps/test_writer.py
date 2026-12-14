"""The test writer step: commit failing acceptance tests for one ticket, before any code."""

from pathlib import PurePosixPath

from ...core import STATUS_SCHEMA, STR, objects
from ...git.git_reads import changed_files, files_on_branch
from ...git.which_tests import is_test
from ...github.issues import same_check
from ...kinds import StopKind
from ...stops import Reason
from ...text import cut
from ..agent_step import Step, made_commits, uncommitted
from ..brief import Brief

NO_TESTS = "no-tests"  # the test writer found no new test to write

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
        # and with no-tests, for each criterion not by hand, the committed test files that
        # cover it (#514)
        "coveredBy": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"criterion": STR, "tests": {"type": "array", "items": STR}},
                "required": ["criterion", "tests"],
            },
        },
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
    file uncommitted; done means it committed tests, and only tests (#321); no-tests means it
    committed nothing. Whether committed tests cover the ticket, the flow checks with
    uncovered(), on the criteria it read before the test writer ran (#514)."""
    wt = ticket.worktree
    problem = uncommitted(ticket, STEP.name)
    if problem:
        return problem
    files = changed_files(wt, before)
    if answer["status"] == NO_TESTS:
        if made_commits(ticket, before):  # what it committed would go to the build unguarded
            return Reason(
                StopKind.TESTS_CHANGED,
                f"the {STEP.name} said {NO_TESTS} but committed: "
                f"{', '.join(files) or 'empty commits'}",
            )
        return None
    if not made_commits(ticket, before):
        return Reason(StopKind.NO_CHANGE, f"the {STEP.name} said done but made no commits")
    others = [f for f in files if not is_test(f)]
    if others:
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the {STEP.name} committed files that aren't tests: {', '.join(others)}",
        )
    return None


def covered(answer, needed):
    """Each criterion of `needed` (the ticket's not by hand) with the committed test files the
    test writer's no-tests `answer` names for it, as {criterion, tests} (#514). It may name a
    criterion without its tags or case; a path loses a leading "./"."""
    said = answer.get("coveredBy")
    said = [c for c in said if isinstance(c, dict)] if isinstance(said, list) else []
    found = []
    for criterion in needed:
        tests = [
            str(PurePosixPath(t))
            for c in said
            if same_check(str(c.get("criterion", "")), criterion)
            for t in (c.get("tests") if isinstance(c.get("tests"), list) else [])
            if isinstance(t, str) and t.strip()
        ]
        found.append({"criterion": criterion, "tests": list(dict.fromkeys(tests))})
    return found


def uncovered(wt, found):
    """Why committed tests don't cover the ticket, as `found` (covered()'s) says, in the
    worktree `wt`: a criterion with no file named, a path outside the repo, a file that isn't
    a test by the one test-path rule, or one not committed on the ticket's branch. A question
    Reason, or None when each criterion has a test file and each is committed there (#514)."""
    if not found:
        return Reason(STEP.stops_as, f"{SAID}, but the ticket has no acceptance criteria")
    bare = [c["criterion"] for c in found if not c["tests"]]
    if bare:
        return naming("no existing test for", bare, "; ")
    paths = list(dict.fromkeys(t for c in found for t in c["tests"]))
    outside = [t for t in paths if PurePosixPath(t).is_absolute() or ".." in PurePosixPath(t).parts]
    if outside:
        return naming("tests outside the repo", outside)
    others = [t for t in paths if not is_test(t)]
    if others:
        return naming("files that aren't tests", others)
    held = files_on_branch(wt, paths)
    missing = [t for t in paths if t not in held]
    return naming("tests not on the branch", missing) if missing else None


SAID = f"the {STEP.name} said {NO_TESTS}"  # how each of uncovered()'s stops starts
SHOWN = 3  # the items a stop names; the rest it counts


def naming(what, items, sep=", "):
    """uncovered()'s stop: the test writer's no-tests named `what`, with SHOWN of the `items`
    and how many more."""
    shown = [cut(x, 80) for x in items[:SHOWN]]
    if len(items) > SHOWN:
        shown.append(f"and {len(items) - SHOWN} more")
    return Reason(STEP.stops_as, f"{SAID}, naming {what}: {sep.join(shown)}")
