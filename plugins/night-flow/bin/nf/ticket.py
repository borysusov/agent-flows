"""A ticket's own steps before it lands: its worktree, its handoff files, the test agent and
the code agent, then the facts the script checks on their work; or, for a resumed night, where
GitHub shows the ticket got to."""

from . import agent, change, github, report
from .events import read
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
    answer = change.run(night, name, n, wt)
    change.ran(night, n, f"{STEPS[name].name} {answer.status}", answer, words=answer.words)
    if answer.status != "done":
        raise Stop(answer.words)
    return answer


def check_record(checks):
    """The code agent's check record as checks.md: each command, its exit and its tail."""
    return "".join(
        f"## `{c.get('command', '')}`: exit {c.get('exit')}\n\n```\n{c.get('tail', '')}\n```\n\n"
        for c in checks
    )


def worktree(night, n, sha):
    """Ticket `n`'s worktree on its branch at `sha`, with its handoff files: a fresh one, so
    one an earlier, cut-off run left is closed first."""
    wt = night.folder / "wt" / str(n)
    if wt.exists():
        night.repo.close_worktree(wt)
    night.repo.free(branch(n), night.folder.parent)
    night.repo.open_worktree(wt, branch(n), sha)
    issue = night.github.issue(n)
    files = {"ticket.md": github.text(issue), **night.github.spec_files([issue])}
    files.update({"review-gate.md": GATE, "tonight.md": tonight(night, n)})
    for name, text in files.items():
        if text:
            change.handoff(wt, name, text)
    agent.ready(night, n, wt)
    return wt


def tonight(night, n):
    """Tonight's tickets, from the night's queued events, ticket `n` marked: "" when it is
    alone tonight."""
    queued = [e for e in read(night.folder) if e["event"] == "queued"]
    mark = {n: " (this ticket)"}
    lines = [f"- #{e['ticket']} {e['title']}{mark.get(e['ticket'], '')}\n" for e in queued]
    head = "# Tonight's tickets\n\nOther agents build the others tonight.\n\n"
    return head + "".join(lines) if len(lines) > 1 else ""


def body(night, n):
    return f"Ticket #{n} of the night `{night.branch}`, built by night-flow."


def build(night, issue):
    """Build ticket `issue` (number and title) and land it; return its PR's URL. Raises Stop."""
    n = issue["number"]
    base = night.repo.fetch(night.branch)
    wt = worktree(night, n, base)
    step(night, "tests", n, wt)
    written = f"{base}..{night.repo.head(wt)}"
    count = night.repo.git("rev-list", "--count", written, cwd=wt)
    night.events.log(n, "tests written", commits=int(count))
    code = step(night, "code", n, wt)
    if night.repo.head(wt) == base:
        raise Stop(f"no agent committed anything on {branch(n)}")
    unclean = night.repo.unclean(wt, branch(n))
    if unclean:
        raise Stop(unclean)
    if code.checks:
        change.handoff(wt, "checks.md", check_record(code.checks))
    landing = change.Change(n, wt, branch(n), night.branch, issue["title"], body(night, n), written)
    return landed(night, landing, change.land(night, landing))


def landed(night, landing, pr):
    """The merged `landing`'s PR `pr`, its worktree closed: one left behind is no stop."""
    try:
        night.repo.close_worktree(landing.wt)
    except Stop as e:
        night.events.log(landing.ticket, "worktree kept", words=e.words)
    return pr


def pick_up(night, issue, before):
    """Ticket `issue` of a resumed night, which its events `before` show started, from where
    GitHub shows it: a PR merged into the night branch is done, a draft one stays stopped, an
    open one goes back to its CI wait at its head on GitHub, with the fix tries the events
    show taken; anything else starts again. Return as night.run_ticket does; raises Stop."""
    n = issue["number"]
    prs = night.github.prs(branch(n), night.branch)
    done = [p for p in prs if p["state"] == "MERGED"]
    going = [p for p in prs if p["state"] == "OPEN"]
    if done:
        night.events.log(n, "merged", pr=done[0]["url"])
        return ""
    if going and going[0]["isDraft"]:
        words = f"{going[0]['url']} is a draft: it was stopped before the night was cut off"
        night.events.log(n, "stopped", words=words)
        return Stop(words)
    if not going:
        night.events.log(n, "started")
        build(night, issue)
        return ""
    return resume_land(night, issue, going[0]["url"], before)


def notes_as_pushed(night, n, before, head):
    """Take ticket `n`'s list of notes back to what its events `before` show at the push of
    `head`, which the resumed night goes on from: the commits a later agent made are gone, so
    its list goes with them."""
    pushes = [i for i, e in enumerate(before) if e["event"] == "pushed" and e["head"] == head[:7]]
    if pushes and report.current(before[: pushes[-1]]) != report.current(before):
        notes = report.current(before[: pushes[-1]])
        night.events.log(n, "notes as pushed", notes=notes)


def resume_land(night, issue, pr, before):
    """Take ticket `issue`'s open PR `pr` back to its CI wait and the rest of its landing, in
    a fresh worktree at its head on GitHub: every pushed head had its review. The test
    agent's commits and the fix tries taken come from the events `before`."""
    n = issue["number"]
    base = night.repo.fetch(night.branch)
    head = night.repo.fetch(branch(n))
    notes_as_pushed(night, n, before, head)
    wt = worktree(night, n, head)
    fork = night.repo.git("merge-base", base, "HEAD", cwd=wt)
    counts = [e["commits"] for e in before if e["event"] == "tests written"]
    written = change.first(night, wt, fork, counts[-1] if counts else 0)
    landing = change.Change(n, wt, branch(n), night.branch, issue["title"], body(night, n), written)
    landed(night, landing, change.land(night, landing, pr, change.tried(before)))
    return ""
