"""The end of the night, after its last ticket: the night review of the whole night's change, a
night fix of its findings landed as a ticket's change is, then the night PR into the default
branch, its red CI fixed through PRs of their own into the night branch. night-flow never
merges the night PR. A resumed night goes on from where its events and GitHub show the end got."""

from . import agent, change, github, report, ticket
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
    agent.ready(night, NIGHT, wt)
    return wt


def landing(night, wt, branch, title="", body=""):
    """A branch of the night's own into the night branch, as change.land() takes it."""
    return change.Change(NIGHT, wt, branch, night.branch, title, body, "")


def landed(night, merged, pr):
    """The PR `pr` of the `merged` landing, its worktree closed."""
    ticket.closed(night, merged.ticket, merged.wt)
    return pr


def undone(evs):
    """What a ticket's current partial notes, in its events `evs`, say its change leaves undone,
    as the end of its text in tickets.md; "" without one."""
    partial = [x for x in report.current(evs) if x["kind"] == "partial"]
    return f"\n## Left undone by its change\n\n{report.listed(partial)}" if partial else ""


def tonights(night, wt, merged):
    """The `merged` tickets into `wt` as the night review and the night fix read them, as
    tickets.md, each with what its change leaves undone; with spec.md and notes.md of every
    spec they belong to."""
    issues = [night.github.issue(n) for n in merged]
    evs = read(night.folder)
    left = [undone([e for e in evs if e["ticket"] == n]) for n in merged]
    texts = [github.text(issue) + said for issue, said in zip(issues, left)]
    change.handoff(wt, "tickets.md", "\n".join(texts))
    for name, text in night.github.spec_files(issues).items():
        change.handoff(wt, name, text)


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


def review(night, night_id, merged, mine, branch):
    """The night review's findings: the ones it gave before a resume, else those of a run of its
    agent on the night branch, in a worktree on `branch`. Stop unless it is done and committed
    nothing."""
    done = report.said(mine, "night review agent done")
    if done:
        return done["findings"]
    wt = worktree(night, NIGHT, branch, night.repo.fetch(night.branch))
    tonights(night, wt, merged)
    head = night.repo.head(wt)
    answer = agent.run(night, STEPS["night-review"], night_id, wt)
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
    return landed(night, found, change.land(night, found, going[0], change.tried(before)))


def fix(night, night_id, merged, findings, mine, branch):
    """The night fix of the night review's `findings` on its own `branch`, landed into the night
    branch; return its PR's URL. Stop unless it is done, clean and committed."""
    done = report.said(mine, "night fix merged")
    if done:
        return done["pr"]
    pr = pick_up(night, NIGHT, branch, mine)
    if pr:
        night.events.log(NIGHT, "night fix merged", pr=pr)
        return pr
    wt = worktree(night, NIGHT, branch, night.repo.fetch(night.branch))
    found = change.numbered(findings)
    change.handoff(wt, "findings.md", f"# The night review's findings\n\n{found}")
    tonights(night, wt, merged)
    head = night.repo.head(wt)
    answer = agent.run(night, STEPS["night-fix"], night_id, wt)
    left = change.left(findings, answer)
    change.ran(night, NIGHT, f"night fix agent {answer.status}", answer, left=left)
    fixing = landing(night, wt, branch, f"Fixes from the night review of {night.branch}")
    change.done_and_clean(night, fixing, answer)
    if night.repo.head(wt) == head:
        raise Stop(f"the night fix agent changed nothing: {answer.words}")
    unfixed = "".join(f"{line}\n" for line in report.left_lines(left))
    did = "worked on" if left else "fixed"
    what = (
        f"The night review of `{night.branch}` found:\n\n{found}\nThe night fix agent {did} "
        f"them on this branch, and said: {answer.words}\n"
        + (f"\nIt left these for the owner:\n\n{unfixed}" if left else "")
    )
    change.handoff(wt, "ticket.md", f"# The night fix\n\n{what}")
    body = report.cut(quiet(what))
    pr = landed(night, fixing, change.land(night, fixing._replace(body=body)))
    night.events.log(NIGHT, "night fix merged", pr=pr)
    return pr


def ci_fix(night, pr, red, branch, k):
    """The `k`th CI fix of the night PR `pr`, whose `red` checks failed: a CI fix agent on
    `branch` from the night branch, its commits' delta review, then its landing there."""
    wt = worktree(night, f"{NIGHT}-ci-{k}", branch, night.repo.fetch(night.branch))
    what = (
        f"CI was red on {pr}, the night's PR into {night.default}. This branch from the night "
        "branch fixes it, and its PR merges into the night branch.\n"
    )
    change.handoff(wt, "ticket.md", f"# A CI fix for the night PR\n\n{what}")
    fixing = landing(night, wt, branch, f"CI fix for the night PR {pr}", quiet(what))
    delta = change.ci_fix(night, fixing, red)
    merged = landed(night, fixing, change.land(night, fixing, delta=delta))
    night.events.log(NIGHT, "CI fix on the night PR merged", pr=merged)


def night_pr(night, night_id, mine, base):
    """Open the night PR as a draft (or find the one open) and wait for its CI: red after its
    re-run goes to a CI fix on a branch named from `base`, within the fix budget; return its URL
    once green. Raises Stop."""
    title = f"night-flow: the night {night_id}"
    body = report.body(night.folder)
    pr = night.github.find_or_open_pr(night.branch, night.default, title, body, draft=True)
    night.events.log(NIGHT, "night PR opened", pr=pr)
    tries = sum(e["event"] == "night PR red" for e in mine)
    if tries:  # a CI fix cut off before it merged
        k = tries
        pick_up(night, f"{NIGHT}-ci-{k}", f"{base}-ci-{k}", mine)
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
        if tries == night.config["maxFixTries"]:
            raise Stop(f"CI is still red on {sha[:7]} ({names}) after {tries} CI fix tries")
        tries += 1
        night.events.log(NIGHT, "night PR red", head=sha[:7], checks=names)
        ci_fix(night, pr, red, f"{base}-ci-{tries}", tries)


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


def finish(night, night_id, before=(), branch=""):
    """The end of the night, once its tickets ended, with the night's events `before` a
    resume: the night review, a night fix of its findings on `branch` (review-fix/<id> unless
    given), the night PR and its CI; then the night PR's body. Return whether each ended well;
    a night that merged no ticket has none."""
    branch = branch or f"review-fix/{night_id}"
    merged = report.merged_tickets(read(night.folder))
    if not merged:
        return True
    mine = [e for e in before if e["ticket"] == NIGHT]
    findings = attempt(
        night, mine, "night review stopped", lambda: review(night, night_id, merged, mine, branch)
    )
    good = findings is not None
    if findings:
        run = lambda: fix(night, night_id, merged, findings, mine, branch)  # noqa: E731
        good = attempt(night, mine, "night fix stopped", run) is not None and good
    good = (
        attempt(night, mine, "night PR stopped", lambda: night_pr(night, night_id, mine, branch))
        and good
    )
    publish(night)
    return bool(good)
