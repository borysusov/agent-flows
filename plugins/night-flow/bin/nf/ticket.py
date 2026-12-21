"""A ticket's own steps before it lands: its worktree, its handoff files, the test agent and
the code agent, then the facts the script checks on their work."""

from . import agent, change
from .outside import Stop
from .steps import STEPS

# what tells the ticket and review-fix skills that this night's tests are under the review gate
# (ADR 0003), not frozen line by line as the old code's protected-tests.md froze them
GATE = (
    "# The review gate\n\n"
    "The tests of this ticket's test agent and the tests from before it are under the review "
    "gate: your skill says what you may change in them and how to give your reason.\n"
)


def branch(n):
    """Ticket `n`'s branch."""
    return f"ticket/{n}"


def step(night, name, n, wt):
    """Run step `name`'s agent; return its Answer, or stop with its words unless done."""
    answer = agent.run(night.outside, STEPS[name], n, wt, night.folder)
    night.events.log(n, f"{STEPS[name].name} {answer.status}", cost=answer.cost)
    if answer.status != "done":
        raise Stop(answer.words)
    return answer


def check_record(checks):
    """The code agent's check record as checks.md: each command, its exit and its tail."""
    return "".join(
        f"## `{c.get('command', '')}`: exit {c.get('exit')}\n\n```\n{c.get('tail', '')}\n```\n\n"
        for c in checks
    )


def build(night, issue):
    """Build ticket `issue` (number and title) and land it; return its PR's URL. Raises Stop."""
    n = issue["number"]
    wt = night.folder / "wt" / str(n)
    base = night.repo.fetch(night.branch)
    night.repo.open_worktree(wt, branch(n), base)
    change.handoff(wt, "ticket.md", night.github.ticket_text(n))
    change.handoff(wt, "review-gate.md", GATE)
    step(night, "tests", n, wt)
    written = f"{base}..{night.repo.head(wt)}"
    code = step(night, "code", n, wt)
    if night.repo.head(wt) == base:
        raise Stop(f"no agent committed anything on {branch(n)}")
    unclean = night.repo.unclean(wt, branch(n))
    if unclean:
        raise Stop(unclean)
    if code.checks:
        change.handoff(wt, "checks.md", check_record(code.checks))
    body = f"Ticket #{n} of the night `{night.branch}`, built by night-flow."
    landing = change.Change(n, wt, branch(n), night.branch, issue["title"], body, written)
    pr = change.land(night, landing)
    try:  # merged: a worktree left behind is no stop
        night.repo.close_worktree(wt)
    except Stop as e:
        night.events.log(n, "worktree kept", words=e.words)
    return pr
