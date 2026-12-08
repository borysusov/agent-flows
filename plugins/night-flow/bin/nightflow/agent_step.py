"""One step's agent run, from its brief to the problem its work shows, if any."""

import collections

from . import process
from .brief import write_brief
from .core import TEST_WRONG
from .kinds import StopKind
from .protected_lines import WORKFLOWS, broken, changed_files, edited_tests, held
from .stops import Reason
from .worktrees import head

# what every step runs on: the ticket's `number` ("night" for the night's steps), its
# `worktree`, its `branch` (None for the night review, which reads the night branch detached),
# its `pr` once open (else None), and its `start`: the ref its own work branched from (the
# night branch for a ticket, the night start tag for the night's steps), else None
Ticket = collections.namedtuple("Ticket", "number worktree branch pr start", defaults=(None,))

# what a step's run gives back: its agent's `answer`, and the `problem` its work shows (a
# Reason), or None
Outcome = collections.namedtuple("Outcome", "answer problem")


def run_step(ask, step, ticket, *, tests=None, facts=None, known=""):
    """Run `step`'s agent on `ticket` (a Ticket) in its worktree, then check its work: first
    the checks every step shares, then the step's own verify. Return Outcome(answer, problem):
    problem is a Reason, or None. `ask` makes the one `claude -p` call (AgentRuns.ask, with
    the ticket's settings); `tests` the test writer's lines no agent may change; `facts` what
    the step's brief takes besides the ticket, as {name: value}; `known` the checks already
    failing on the default branch, for the agent's prompt. A budget hit, a usage limit, Ctrl+C
    or a crash still raises from `ask`."""
    wt = ticket.worktree
    before = start_of(wt)
    prompt = write_brief(step.brief(ticket, **(facts or {})), ticket, known)
    answer = ask(ticket, prompt, step.RUN, schema=step.SCHEMA)
    step.tidy(ticket)
    problem = shared_problem(step, answer, broken(wt, before, tests or {}))
    return Outcome(answer, problem or step.verify(ticket, before, answer))


def start_of(wt):
    """The commit a step's agent starts from, which its checks compare with: HEAD, or in a
    rebase the script started and left to the agent, the branch's head before it (#322)."""
    orig = wt / process.run("git", "rev-parse", "--git-path", "rebase-merge/orig-head", cwd=wt)
    return orig.read_text().strip() if orig.is_file() else head(wt)


def untouched(ticket):
    """The tidy(ticket) of a step whose agent leaves nothing to put back in its worktree.
    Every step has a tidy, run right after its agent, before any check (the rebase's aborts a
    rebase its agent left unfinished)."""


def undo_rewrites(ticket):
    """The tidy(ticket) of a step that only reads the code: what its test run rewrote in the
    tracked files of its worktree (a snapshot, a lockfile) is undone. A commit stays: its
    verify sees it."""
    process.run("git", "checkout", "--", ".", cwd=ticket.worktree)


def done_means_committed(kind, name):
    """The verify(ticket, before, answer) of a step whose done means it committed in the
    ticket's worktree since `before`: a problem of `kind`, naming the step's agent `name`, or
    None."""

    def verify(ticket, before, answer):
        if not committed(ticket.worktree, before):
            return Reason(kind, f"the {name} said done but made no commits")
        return None

    return verify


def keeps_tests(name, next_verify=None):
    """The verify(ticket, before, answer) of a fix step, which may add tests but not weaken the
    ones it found: a tests-changed problem, naming the step's agent `name`, when its commits
    since `before` changed or deleted a test file that existed where the ticket's own work
    starts (its `start`; with none, at `before`), or touched a CI workflow; else
    `next_verify`, if any. A skipped, loosened or deleted test would merge once CI is green;
    a test the ticket (or the night) added itself it may still fix."""

    def verify(ticket, before, answer):
        wt = ticket.worktree
        base = work_start(ticket, before)
        workflows = [f for f in changed_files(wt, before) if f.startswith(WORKFLOWS)]
        files = [f for f in edited_tests(wt, before) if held(wt, base, f)] + workflows
        if files:
            return Reason(
                StopKind.TESTS_CHANGED,
                f"the {name} changed existing tests or CI workflows: {', '.join(files)}",
            )
        return next_verify(ticket, before, answer) if next_verify else None

    return verify


def work_start(ticket, before):
    """The commit the ticket's own work branched from: where its branch meets its `start`
    (after a rebase too), else `before` when it has no start or git can't find one."""
    if not ticket.start:
        return before
    r = process.try_run("git", "merge-base", "HEAD", ticket.start, cwd=ticket.worktree)
    return r.stdout.strip() if r.returncode == 0 else before


def shared_problem(step, answer, changed):
    """The checks every step shares, after its agent ran, in this order: the test
    writer's lines are intact (`changed` names the files whose lines aren't), and the agent
    didn't stop (a stop is of the step's KIND). A problem (a Reason), or None. No push needs
    no check: the agent's command line and the guard hook refuse it first."""
    status, message = answer.get("status"), answer.get("message", "")
    if changed:
        return Reason(
            StopKind.TESTS_CHANGED, f"the {step.NAME} changed the acceptance tests: {changed}"
        )
    if status == TEST_WRONG:
        return Reason(StopKind.TEST_WRONG, f"the {step.NAME} says a test is wrong: {message}")
    if status not in step.DONE:
        return Reason(step.KIND, f"the {step.NAME} says {status}: {message}")
    return None


def committed(wt, before):
    """A step's agent made at least one commit in `wt` since `before`: a fact its verify checks."""
    return process.run("git", "rev-list", "--count", f"{before}..HEAD", cwd=wt) != "0"
