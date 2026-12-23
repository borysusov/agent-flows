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
# what the owner does about a branch that keeps its ticket from starting
DELETE = "if that work can go, delete the branch to start from scratch"


def branch(n):
    """Ticket `n`'s branch."""
    return f"ticket/{n}"


def maker(night, n, head):
    """The night on this computer whose events show it made commit `head` of a branch of ticket
    `n`'s, as (its id, the ticket's events there), or None. An author's name proves nothing,
    since agents commit with the owner's git identity."""
    for folder in night.folder.parent.glob("v2-*"):
        with contextlib.suppress(ValueError):  # a file cut off mid line proves nothing
            mine = [e for e in read(folder) if e["ticket"] == n]
            if head[:7] in [e.get("head") for e in mine]:
                return folder.name[3:], mine
    return None


def not_ours(name, head):
    return (
        f"{name} is on origin at {head[:7]}, and no night on this computer shows that "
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
        return not_ours(branch(n), head)
    night_id, mine = found
    if report.LABEL_OFF in [e["event"] for e in mine]:
        return ""
    return (
        f"{branch(n)} is on origin from the night {night_id}, which was cut off or couldn't "
        f"take the ticket's label off: {DELETE}"
    )


def clear(night, n, name):
    """Make way for the branch `name`, ticket `n`'s or the night's own, to start from scratch: say
    on its old PR which night replaces it and close that, then take the branch off origin. A
    night cut off in the middle does it again. Stop, touching nothing, over someone else's
    commit."""
    head = night.repo.on_origin(name)
    if head and not maker(night, n, head):
        raise Stop(not_ours(name, head))
    if head:
        replace(night, n, name, head)
    night.repo.remove(name, head)


def replace(night, n, name, head):
    """Say on GitHub that tonight replaces the work of `n` on branch `name` at `head`: on each PR
    that is open or keeps that commit, or on the ticket's issue when none does. A merged PR stays
    as it is."""
    prs = night.github.prs(name)
    prs = [p for p in prs if p["state"] == "OPEN" or p["headRefOid"] == head]
    left = [p for p in prs if p["state"] != "MERGED"]
    if left or (not prs and n != "night"):  # the night's own branches have no issue
        words = f"The night `{night.branch}` starts this again from scratch and replaces "
        night.github.replaced(n, left, f"{words}this work, which ended at {head}.")
    night.events.log(n, "replaced", was=head[:7])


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
    """Ticket `n`'s worktree on its branch at `sha`, with its handoff files."""
    wt = agent.worktree(night, n, str(n), branch(n), sha)
    issue = night.github.issue(n)
    files = {"ticket.md": github.text(issue), **night.github.spec_files([issue])}
    files.update({"review-gate.md": GATE, "tonight.md": tonight(night, n)})
    for name, text in files.items():
        if text:
            change.handoff(wt, name, text)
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
    """Build ticket `issue` (number and title) from scratch, in place of what an earlier try left,
    and land it; return its PR's URL. Raises Stop."""
    n = issue["number"]
    clear(night, n, branch(n))
    for old in night.folder.parent.glob(f"v2-*/wt/{n}"):
        shutil.rmtree(old, ignore_errors=True)
    if github.STOPPED in [x["name"] for x in night.github.ticket_facts(n)["labels"]]:
        night.github.not_stopped(n)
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


def pick_up(night, issue):
    """Ticket `issue`, which a resumed night was in the middle of, by its PR into the night branch
    on GitHub: a merged one is done, a draft one stays stopped, and anything else starts again.
    Return as night.run_ticket does; raises Stop."""
    n = issue["number"]
    prs = night.github.prs(branch(n), night.branch)
    done = [p for p in prs if p["state"] == "MERGED"]
    if done:
        night.events.log(n, "merged", pr=done[0]["url"])
        return ""
    drafts = [p["url"] for p in prs if p["state"] == "OPEN" and p["isDraft"]]
    if drafts:
        words = f"{drafts[0]} is a draft: it was stopped before the night was cut off"
        night.events.log(n, "stopped", words=words)
        return Stop(words)
    night.events.log(n, "started")
    build(night, issue)
    return ""
