"""The end of the night, after its last ticket: the night review of the whole night's change, a
night fix of its findings landed as a ticket's change is, then the night PR into the default
branch, its red CI fixed through PRs of their own into the night branch. night-flow never
merges the night PR. A resumed night goes on from where its events and GitHub show the end got."""

from . import agent, change, report, ticket
from .events import read
from .outside import Stop
from .quiet import quiet
from .steps import STEPS

NIGHT = "night"  # what the night's own steps run on, as a ticket's run on its number


def worktree(night, name, branch, sha):
    """A fresh worktree `name` in the night folder, on a new `branch` at `sha`."""
    wt = night.folder / "wt" / name
    if wt.exists():
        night.repo.close_worktree(wt)
    night.repo.open_worktree(wt, branch, sha)
    return wt


def landing(night, wt, branch, title="", body=""):
    """A branch of the night's own into the night branch, as change.land() takes it."""
    return change.Change(NIGHT, wt, branch, night.branch, title, body, "")


def tickets_md(night, merged):
    """The merged tickets as the night review and the night fix read them."""
    return "\n".join(night.github.ticket_text(n) for n in merged)


def attempt(night, mine, event, run):
    """`run()`'s answer, or None when it stops, its words logged as `event`. A step the night's
    events `mine` before a resume show stopped stays stopped."""
    if report.said(mine, event):
        return None
    try:
        return run()
    except Stop as e:
        night.events.log(NIGHT, event, words=e.words)
        return None


def review(night, night_id, merged, mine):
    """The night review's findings: the ones it gave before a resume, else those of a run of its
    agent on the night branch. Stop unless it is done and committed nothing."""
    done = report.said(mine, "night review agent done")
    if done:
        return done["findings"]
    wt = worktree(night, NIGHT, f"review-fix/{night_id}", night.repo.fetch(night.branch))
    change.handoff(wt, "tickets.md", tickets_md(night, merged))
    head = night.repo.head(wt)
    answer = agent.run(night.outside, STEPS["night-review"], night_id, wt, night.folder)
    if night.repo.head(wt) != head:
        raise Stop("the night review agent committed, and a review commits nothing")
    said = {"findings": answer.findings} if answer.status == "done" else {"words": answer.words}
    change.ran(night, NIGHT, f"night review agent {answer.status}", answer, **said)
    if answer.status != "done":
        raise Stop(answer.words)
    return answer.findings


def pick_up(night, name, branch, before):
    """A branch of the end that a resumed night finds on GitHub: a merged PR gives its URL, an
    open one goes back to its CI wait and landing at its head on GitHub, with the fix tries the
    events `before` show; none gives None."""
    if not before:
        return None
    prs = night.github.prs(branch, night.branch)
    done = [p["url"] for p in prs if p["state"] == "MERGED"]
    going = [p["url"] for p in prs if p["state"] == "OPEN"]
    if done or not going:
        return (done or [None])[0]
    found = landing(night, worktree(night, name, branch, night.repo.fetch(branch)), branch)
    return ticket.landed(night, found, change.land(night, found, going[0], change.tried(before)))


def fix(night, night_id, merged, findings, mine):
    """The night fix of the night review's `findings` on its own branch, landed into the night
    branch; return its PR's URL. Stop unless it is done, clean and committed."""
    done = report.said(mine, "night fix merged")
    branch = f"review-fix/{night_id}"
    if done:
        return done["pr"]
    pr = pick_up(night, NIGHT, branch, mine)
    if pr:
        night.events.log(NIGHT, "night fix merged", pr=pr)
        return pr
    wt = worktree(night, NIGHT, branch, night.repo.fetch(night.branch))
    found = change.numbered(findings)
    change.handoff(wt, "findings.md", f"# The night review's findings\n\n{found}")
    change.handoff(wt, "tickets.md", tickets_md(night, merged))
    head = night.repo.head(wt)
    answer = agent.run(night.outside, STEPS["night-fix"], night_id, wt, night.folder)
    change.ran(night, NIGHT, f"night fix agent {answer.status}", answer)
    fixing = landing(night, wt, branch, f"Fixes from the night review of {night.branch}")
    change.done_and_clean(night, fixing, answer)
    if night.repo.head(wt) == head:
        raise Stop(f"the night fix agent changed nothing: {answer.words}")
    what = (
        f"The night review of `{night.branch}` found:\n\n{found}\nThe night fix agent fixed "
        f"them on this branch, and said: {answer.words}\n"
    )
    change.handoff(wt, "ticket.md", f"# The night fix\n\n{what}")
    body = report.cut(quiet(f"{what}\nOpened by night-flow.\n"))
    pr = ticket.landed(night, fixing, change.land(night, fixing._replace(body=body)))
    night.events.log(NIGHT, "night fix merged", pr=pr)
    return pr


def ci_fix(night, night_id, pr, red, k):
    """The `k`th CI fix of the night PR `pr`, whose `red` checks failed: a CI fix agent on a
    branch from the night branch, its commits' delta review, then its landing there."""
    branch = f"review-fix/{night_id}-ci-{k}"
    wt = worktree(night, f"{NIGHT}-ci-{k}", branch, night.repo.fetch(night.branch))
    what = (
        f"CI was red on {pr}, the night's PR into {night.default}. This branch from the night "
        "branch fixes it, and its PR merges into the night branch.\n"
    )
    change.handoff(wt, "ticket.md", f"# A CI fix for the night PR\n\n{what}")
    fixing = landing(night, wt, branch, f"CI fix for the night PR {pr}", quiet(what))
    delta = change.ci_fix(night, fixing, red)
    merged = ticket.landed(night, fixing, change.land(night, fixing, delta=delta))
    night.events.log(NIGHT, "CI fix on the night PR merged", pr=merged)


def night_pr(night, night_id, mine):
    """Open the night PR as a draft (or find the one open) and wait for its CI: red after its
    re-run goes to a CI fix, within the fix budget; return its URL once green. Raises Stop."""
    title = f"night-flow: the night {night_id}"
    body = report.body(night.folder)
    pr = night.github.find_or_open_pr(night.branch, night.default, title, body, draft=True)
    night.events.log(NIGHT, "night PR opened", pr=pr)
    tries = sum(e["event"] == "night PR red" for e in mine)
    if tries:  # a CI fix cut off before it merged
        k = tries
        pick_up(night, f"{NIGHT}-ci-{k}", f"review-fix/{night_id}-ci-{k}", mine)
    waiting = landing(night, None, night.branch)
    while True:
        sha = night.repo.fetch(night.branch)
        state, red = change.checked(night, waiting, pr, sha)
        if state == "DIRTY":
            raise Stop(f"{pr} conflicts with {night.default}: /night-flow:morning helps")
        if not red:
            night.events.log(NIGHT, "night PR green", head=sha[:7])
            return pr
        names = ", ".join(map(change.name, red))
        if tries == change.MAX_FIX_TRIES:
            raise Stop(f"CI is still red on {sha[:7]} ({names}) after {tries} CI fix tries")
        tries += 1
        night.events.log(NIGHT, "night PR red", head=sha[:7], checks=names)
        ci_fix(night, night_id, pr, red, tries)


def publish(night):
    """The night PR's body, now report.md as the night's events give it; a PR GitHub won't
    take it for keeps the body it had."""
    pr = report.said(read(night.folder), "night PR opened")
    if not pr:
        return
    try:
        night.github.edit_body(pr["pr"], report.body(night.folder))
    except Stop as e:
        night.events.log(NIGHT, "night PR not edited", words=e.words)


def finish(night, night_id, before=()):
    """The end of the night, once its tickets ended, with the night's events `before` a
    resume: the night review, a night fix of its findings, the night PR and its CI; then the
    night PR's body. Return whether each ended well; a night that merged no ticket has none."""
    merged = report.merged_tickets(read(night.folder))
    if not merged:
        return True
    mine = [e for e in before if e["ticket"] == NIGHT]
    findings = attempt(
        night, mine, "night review stopped", lambda: review(night, night_id, merged, mine)
    )
    good = findings is not None
    if findings:
        run = lambda: fix(night, night_id, merged, findings, mine)  # noqa: E731
        good = attempt(night, mine, "night fix stopped", run) is not None and good
    good = (
        attempt(night, mine, "night PR stopped", lambda: night_pr(night, night_id, mine)) and good
    )
    publish(night)
    return bool(good)
