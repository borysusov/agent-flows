"""A ticket's own steps before it lands: its worktree, its handoff files, the test agent and
the code agent, then the facts the script checks on their work."""

from . import agent, change
from .outside import Stop
from .steps import STEPS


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
    step(night, "tests", n, wt)
    code = step(night, "code", n, wt)
    if night.repo.head(wt) == base:
        raise Stop(f"no agent committed anything on {branch(n)}")
    unclean = night.repo.unclean(wt, branch(n))
    if unclean:
        raise Stop(unclean)
    if code.checks:
        change.handoff(wt, "checks.md", check_record(code.checks))
    body = f"Ticket #{n} of the night `{night.branch}`, built by night-flow."
    pr = change.land(night, change.Change(n, wt, branch(n), night.branch, issue["title"], body))
    night.repo.close_worktree(wt)
    return pr
