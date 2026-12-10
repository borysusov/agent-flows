"""One step's agent run, from its brief to the problem its work shows, if any."""

import collections
import dataclasses
import typing

from .. import process
from ..core import STATUS_SCHEMA, TEST_WRONG
from ..git.existing_lines import changes_lines_at
from ..git.git_reads import DiffFailed, changed_files
from ..git.protected_lines import broken
from ..git.which_tests import WORKFLOWS, edited_tests
from ..git.worktrees import head
from ..kinds import StopKind
from ..stops import Reason, TicketStop
from ..text import cut
from .brief import write_brief

# what every step runs on: the ticket's `number` ("night" for the night's steps), its
# `worktree`, its `branch` (None for the night review, which reads the night branch detached),
# its `pr` once open (else None), and its `start`: the night start tag, where its steps
# read which tests are existing ones (#437), else None
# `kept_base`: the commit a kept branch sat on in its earlier night, for its rebase (#448)
Ticket = collections.namedtuple(
    "Ticket", "number worktree branch pr start kept_base", defaults=(None, None)
)

# what a step's run gives back: its agent's `answer`, and the `problem` its work shows (a
# Reason), or None
Outcome = collections.namedtuple("Outcome", "answer problem")


def untouched(ticket):
    """A step's tidy(ticket) when its agent leaves nothing to put back in its worktree."""


@dataclasses.dataclass(frozen=True)
class Step:
    """Who a step is, in one record its module holds as STEP; its brief() and verify() are the
    module's own functions."""

    # both stay: `run` is a key the script and old nights' files read, `name` the words a
    # person reads; the build's are "build" and "implementer"
    run: str  # names its run: its run file, its night.log lines, its board line
    name: str  # how a problem names its agent
    stops_as: StopKind  # the kind of a stop when its agent says it can't finish
    # its answer's schema: a status and a message unless it says more
    schema: dict = dataclasses.field(default_factory=lambda: STATUS_SCHEMA)
    done: tuple = ("done",)  # the statuses that say its job is done; any other is a stop
    # what it puts back right after its agent, before any check (the rebase's aborts a rebase
    # its agent left unfinished)
    tidy: typing.Callable = untouched


def run_step(ask, step, ticket, *, tests=None, facts=None, known=""):
    """Run `step`'s agent on `ticket` (a Ticket) in its worktree, then check its work: first
    the checks every step shares, then the step's own verify. `step` is a step's module: its
    STEP, brief() and verify(). Return Outcome(answer, problem):
    problem is a Reason, or None. `ask` makes the one `claude -p` call (AgentRuns.ask, with
    the ticket's settings); `tests` the test writer's lines no agent may change; `facts` what
    the step's brief takes besides the ticket, as {name: value}; `known` the checks already
    failing on the default branch, for the agent's prompt. A budget hit, a usage limit, Ctrl+C
    or a crash still raises from `ask`."""
    wt = ticket.worktree
    before = start_of(wt)
    prompt = write_brief(step.brief(ticket, **(facts or {})), ticket, known)
    answer = ask(ticket, prompt, step.STEP.run, schema=step.STEP.schema)
    step.STEP.tidy(ticket)
    return Outcome(answer, guard_read(lambda: checked(step, ticket, before, answer, tests)))


def checked(step, ticket, before, answer, tests):
    """The problem `step`'s work on `ticket` shows since `before`: the checks every step shares,
    then its own verify. A problem (a Reason), or None."""
    changed = ", ".join(broken(ticket.worktree, before, tests or {}))
    changed = changed and f"{changed} (lines the test writer wrote were changed or removed)"
    return common_checks(step.STEP, answer, changed) or step.verify(ticket, before, answer)


def guard_read(read):
    """`read()`: what reads the git diffs behind the protected lines, a step's checks or the
    flow's reads of the test writer's commits. A git diff that fails stops this ticket only:
    without it the script can't tell which lines to protect (#368). Its stop's kind keeps its
    key, test-guard, so old nights still read."""
    try:
        return read()
    except DiffFailed as e:  # this ticket's git trouble, not the night's
        reason = Reason(StopKind.TEST_GUARD, f"can't read the protected lines: {e}")
        raise TicketStop(reason) from e


def start_of(wt):
    """The commit a step's agent starts from, which its checks compare with: HEAD, or in a
    rebase the script started and left to the agent, the branch's head before it (#322)."""
    orig = wt / process.run("git", "rev-parse", "--git-path", "rebase-merge/orig-head", cwd=wt)
    return orig.read_text().strip() if orig.is_file() else head(wt)


def undo_rewrites(ticket):
    """The tidy(ticket) of a step that only reads the code: what its test run rewrote in the
    tracked files of its worktree (a snapshot, a lockfile) is undone. A commit stays: its
    verify sees it."""
    process.run("git", "checkout", "--", ".", cwd=ticket.worktree)


def changed_tests(ticket, before, name):
    """The problem of a fix step, which may add tests but not weaken the ones it found: a
    tests-changed Reason, naming the step's agent `name`, when its commits since `before`
    changed or deleted lines of a test file as it was at the ticket's `start` (the night start
    tag; with none, at `before`), or touched a CI workflow; else None. A skipped, loosened or
    deleted test would merge once CI is green; a test the ticket, the night or an earlier
    ticket of the night added it may still fix (#437): the ticket review sees it as a red
    flag."""
    wt = ticket.worktree
    base = work_start(ticket, before)
    workflows = [f for f in changed_files(wt, before) if f.startswith(WORKFLOWS)]
    edited = edited_tests(wt, before)
    files = [f for f in edited if changes_lines_at(wt, base, before, f)] + workflows
    if files:
        return Reason(
            StopKind.TESTS_CHANGED,
            f"the {name} changed existing tests or CI workflows: {', '.join(files)}",
        )
    return None


def work_start(ticket, before):
    """The commit the ticket's own work branched from: where its branch meets its `start`
    (after a rebase too), else `before` when it has no start or git can't find one."""
    if not ticket.start:
        return before
    r = process.try_run("git", "merge-base", "HEAD", ticket.start, cwd=ticket.worktree)
    return r.stdout.strip() if r.returncode == 0 else before


def common_checks(step, answer, changed):
    """The checks every `step` (a Step) shares, after its agent ran, in this order: the test
    writer's lines are intact (`changed` names the files whose lines aren't), and the agent
    didn't stop (a stop is of the step's stops_as). A problem (a Reason), or None. No push needs
    no check: the agent's command line and the guard hook refuse it first."""
    status, message = answer.get("status"), answer.get("message", "")
    if changed:
        return Reason(
            StopKind.TESTS_CHANGED, f"the {step.name} changed the acceptance tests: {changed}"
        )
    if status == TEST_WRONG:
        return Reason(StopKind.TEST_WRONG, f"the {step.name} says a test is wrong: {message}")
    if status not in step.done:
        return Reason(step.stops_as, f"the {step.name} says {status}: {message}")
    return None


def uncommitted(ticket, name):
    """A no-change Reason, naming the step's agent `name`, when it left a change to a tracked
    file uncommitted in the ticket's worktree: a fact its verify checks. Else None."""
    left = process.run("git", "status", "--porcelain", "--untracked-files=no", cwd=ticket.worktree)
    if left:
        return Reason(
            StopKind.NO_CHANGE, f"the {name} left changes it didn't commit: {cut(left, 200)}"
        )
    return None


def committed_fix(ticket, before, step):
    """The verify a fix step that must commit shares (the CI fix, the night fix): done means
    its agent committed a fix, which changes no existing test and no CI workflow. A problem (a
    Reason, of `step`'s stops_as when it made no commits), or None."""
    problem = changed_tests(ticket, before, step.name)
    if problem or made_commits(ticket, before):
        return problem
    return Reason(step.stops_as, f"the {step.name} said done but made no commits")


def read_only(ticket, before, step):
    """The verify a review step shares (the ticket review, the night review): it only reads the
    code, so a commit since `before` is a problem of `step`'s stops_as. Else None."""
    if head(ticket.worktree) != before:
        return Reason(step.stops_as, f"the {step.name} committed; it may only read the code")
    return None


def made_commits(ticket, before):
    """A step's agent made at least one commit in the ticket's worktree since `before`: a fact
    its verify checks."""
    out = process.run("git", "rev-list", "--count", f"{before}..HEAD", cwd=ticket.worktree)
    return out != "0"
