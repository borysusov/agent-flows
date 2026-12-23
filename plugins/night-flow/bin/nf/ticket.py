"""A ticket's own steps before it lands: its worktree, its handoff files, the test agent and
the code agent, then the facts the script checks on their work; or, for a resumed night, where
GitHub shows the ticket got to."""

import contextlib
import shutil

from . import agent, change, github, report
from .events import read
from .outside import Stop
from .steps import STEPS

# what tells a ticket's agents that its tests are under the review gate (ADR 0003); a branch of
# the night's own has no such file, and its agents leave the tests from before it alone
GATE = (
    "# The review gate\n\n"
    "The tests of this ticket's test agent and the tests from before it are under the review "
    "gate: your skill says what you may change in them and how to give your reason.\n"
)
# the event of a resumed ticket whose branch has a commit its night didn't make
OTHERS = "someone else's commit"
# what the owner does about a branch that keeps its ticket from starting
DELETE = "if that work can go, delete the branch, and the ticket starts from scratch"


def branch(n):
    """Ticket `n`'s branch."""
    return f"ticket/{n}"


def made(evs):
    """The commits night-flow's agents left ticket branches at, as a ticket's events `evs` name
    them. Those after an OTHERS event sit on someone else's commit, until the ticket starts
    again."""
    heads, ours = set(), True
    for e in evs:
        ours = e["event"] != OTHERS and (ours or e["event"] == "started")
        if ours and "head" in e:
            heads.add(e["head"])
    return heads


def maker(night, n, head):
    """The night on this computer whose events show it made commit `head` of ticket `n`'s
    branch, as (its id, the ticket's events there), or None. An author's name proves nothing,
    since agents commit with the owner's git identity."""
    for folder in night.folder.parent.glob("v2-*"):
        with contextlib.suppress(ValueError):  # a file cut off mid line proves nothing
            mine = [e for e in read(folder) if e["ticket"] == n]
            if head[:7] in made(mine):
                return folder.name[3:], mine
    return None


def not_ours(n, head):
    return (
        f"{branch(n)} is on origin at {head[:7]}, and no night on this computer shows that "
        f"night-flow made that commit: {DELETE}"
    )


def held(night, n):
    """Why ticket `n`'s branch on origin keeps it from starting, or "" when nothing does: night-flow
    made its head, and that night took the night's label off, so someone put it back."""
    head = night.repo.on_origin(branch(n))
    if not head:
        return ""
    found = maker(night, n, head)
    if not found:
        return not_ours(n, head)
    night_id, mine = found
    if report.LABEL_OFF in [e["event"] for e in mine]:
        return ""
    return (
        f"{branch(n)} is on origin from the night {night_id}, which was cut off or couldn't "
        f"take the ticket's label off: {DELETE}"
    )


def clear(night, n):
    """Make way for ticket `n` to start from scratch: say on its old PR which night replaces it
    and close that, take away its branch and worktree, and take off its stopped label. A night
    cut off in the middle does it again. Stop, touching nothing, over someone else's commit."""
    head = night.repo.on_origin(branch(n))
    if head and not maker(night, n, head):
        raise Stop(not_ours(n, head))
    if head:
        replace(night, n, head)
    night.repo.free(branch(n), night.folder.parent, head)
    night.repo.remove(branch(n), head)
    if github.STOPPED in [x["name"] for x in night.github.ticket_facts(n)["labels"]]:
        night.github.not_stopped(n)


def replace(night, n, head):
    """Say on GitHub that tonight replaces ticket `n`'s work at `head`: on each PR that is open
    or keeps that commit, or on the issue when none does. A merged PR stays as it is."""
    prs = night.github.prs(branch(n))
    prs = [p for p in prs if p["state"] == "OPEN" or p["headRefOid"] == head]
    left = [p for p in prs if p["state"] != "MERGED"]
    if left or not prs:
        words = f"The night `{night.branch}` starts ticket #{n} again from scratch and replaces "
        night.github.replaced(n, left, f"{words}this work, which ended at {head}.")
    night.events.log(n, "replaced", at=head[:7])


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
    """Build ticket `issue` (number and title) from scratch and land it; return its PR's URL.
    Raises Stop."""
    n = issue["number"]
    clear(night, n)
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
    return change.land(night, landing)


def closed(night, n, wt):
    """Close the merged `n`'s worktree `wt`: one left behind is no stop."""
    try:
        night.repo.close_worktree(wt)
    except Stop as e:
        night.events.log(n, "worktree kept", words=e.words)


def tidy(night, n):
    """Remove what the merged ticket `n` needs no more, its PR keeping its commits: its worktree,
    its temp folder and its branch, here and on origin. What can't go is an event, no stop: a
    branch with a commit that didn't merge stays."""
    wt = night.folder / "wt" / str(n)
    if wt.exists():
        closed(night, n, wt)
    shutil.rmtree(night.folder / "tmp" / str(n), ignore_errors=True)
    night.repo.drop(branch(n))
    try:
        head = night.repo.on_origin(branch(n))
        prs = night.github.prs(branch(n), night.branch) if head else []
        if head and head not in [p["headRefOid"] for p in prs if p["state"] == "MERGED"]:
            raise Stop(f"its last commit, {head[:7]}, didn't merge")
        if head:
            night.repo.remove(branch(n), head, once=True)
    except Stop as e:
        night.events.log(n, "branch kept", words=e.words)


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
    if head[:7] not in made(before):
        night.events.log(n, OTHERS, at=head[:7])
    notes_as_pushed(night, n, before, head)
    wt = worktree(night, n, head)
    fork = night.repo.git("merge-base", base, "HEAD", cwd=wt)
    counts = [e["commits"] for e in before if e["event"] == "tests written"]
    written = change.first(night, wt, fork, counts[-1] if counts else 0)
    landing = change.Change(n, wt, branch(n), night.branch, issue["title"], body(night, n), written)
    change.land(night, landing, pr, change.tried(before))
    return ""
