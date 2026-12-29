"""The end of the night, after its last ticket: the night review of the whole night's change, a
night fix of its findings landed as a ticket's change is, then the night PR into the default
branch, its red CI fixed through PRs of their own into the night branch. night-flow never
merges the night PR. A resumed night goes on from where its events and GitHub show the end got."""

from . import agent, change, events, github, report, ticket
from .events import last, read, since
from .outside import Stop
from .quiet import quiet

NIGHT = "night"  # what the night's own steps run on, as a ticket's run on its number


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
    left = [undone(read(night.folder, n)) for n in merged]
    texts = [github.text(issue) + said for issue, said in zip(issues, left)]
    change.handoff(wt, "tickets.md", "\n".join(texts))
    for name, text in night.github.spec_files(issues).items():
        change.handoff(wt, name, text)


def attempt(night, mine, event, run):
    """`run()`'s answer, or None when it stops, its words logged as `event`. A step the night's
    events `mine` show stopped before a resume stays stopped."""
    if last(mine, event):
        return None
    try:
        return run()
    except Stop as e:
        night.events.log(NIGHT, event, words=e.words)
        return None


def found_or_words(answer):
    """What the night review's event keeps of its `answer`."""
    done = answer.status == "done"
    return {"findings": answer.findings} if done else {"words": answer.words}


def review(night, merged, mine, branch):
    """The night review's findings: the ones it gave before a resume, else those of a run of its
    agent on the night branch, in a worktree on `branch`. Stop unless it is done and committed
    nothing."""
    done = last(mine, "night review agent done")
    if done:
        return done["findings"]
    wt = agent.worktree(night, NIGHT, NIGHT, branch, night.repo.fetch(night.branch))
    tonights(night, wt, merged)
    reviewed = landing(night, wt, branch)
    return change.run(night, "night-review", reviewed, on=night.id, facts=found_or_words).findings


def fix(night, merged, findings, mine, branch):
    """The night fix of the night review's `findings` on its own `branch`, landed into the night
    branch; return its PR's URL. Stop unless it is done, clean and committed."""
    done = last(mine, "night fix merged")
    if done:
        return done["pr"]
    prs = night.github.prs(branch, night.branch) if last(mine, "resumed") else []
    landed_pr = next((p["url"] for p in prs if p["state"] == "MERGED"), "")
    if landed_pr:  # the night was cut off before it could say so
        night.events.log(NIGHT, "night fix merged", pr=landed_pr)
        return landed_pr
    ticket.clear(night, NIGHT, branch)
    wt = agent.worktree(night, NIGHT, NIGHT, branch, night.repo.fetch(night.branch))
    found = change.numbered(findings)
    change.handoff(wt, "findings.md", f"# The night review's findings\n\n{found}")
    tonights(night, wt, merged)
    fixing = landing(night, wt, branch, f"Fixes from the night review of {night.branch}")
    kept = lambda a: {"left": change.left(findings, a)}  # noqa: E731
    answer = change.run(night, "night-fix", fixing, on=night.id, facts=kept)
    left = kept(answer)["left"]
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
    ticket.clear(night, NIGHT, branch)
    base = night.repo.fetch(night.branch)
    wt = agent.worktree(night, NIGHT, f"{NIGHT}-ci-{k}", branch, base)
    what = (
        f"CI was red on {pr}, the night's PR into {night.default}. This branch from the night "
        "branch fixes it, and its PR merges into the night branch.\n"
    )
    change.handoff(wt, "ticket.md", f"# A CI fix for the night PR\n\n{what}")
    fixing = landing(night, wt, branch, f"CI fix for the night PR {pr}", quiet(what))
    delta = change.ci_fix(night, fixing, red)
    merged = landed(night, fixing, change.land(night, fixing, delta=delta))
    night.events.log(NIGHT, "CI fix on the night PR merged", pr=merged)


def night_pr(night, mine, base):
    """Open the night PR as a draft (or find the one open) and wait for its CI: red after its
    re-run goes to a CI fix on a branch named from `base`, within the fix budget; return its URL
    once green. Raises Stop."""
    title = f"night-flow: the night {night.id}"
    body = report.body(night.folder)
    pr = night.github.find_or_open_pr(night.branch, night.default, title, body, draft=True)
    night.events.log(NIGHT, "night PR opened", pr=pr)
    # one cut off before it merged starts again, on the same branch
    tries = sum(e["event"] == "CI fix on the night PR merged" for e in mine)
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
    pr = last(read(night.folder), "night PR opened")
    if not pr:
        return
    try:
        night.github.edit_body(pr["pr"], report.body(night.folder))
    except Stop as e:
        night.events.log(NIGHT, "night PR not edited", words=e.words)


def finish(night, branch=""):
    """The end of the night, once its tickets ended: the night review, a night fix of its
    findings on `branch` (review-fix/<id> unless given), the night PR and its CI; then the night
    PR's body. Each goes on from where the night's own events show it got before a resume, but
    for those before `review again`. Return whether each ended well; a night that merged no
    ticket has none."""
    branch = branch or f"review-fix/{night.id}"
    merged = events.merged(read(night.folder))
    if not merged:
        return True
    mine = since(read(night.folder, NIGHT), report.AGAIN)
    findings = attempt(
        night, mine, "night review stopped", lambda: review(night, merged, mine, branch)
    )
    good = findings is not None
    if findings:
        run = lambda: fix(night, merged, findings, mine, branch)  # noqa: E731
        good = attempt(night, mine, "night fix stopped", run) is not None and good
    good = attempt(night, mine, "night PR stopped", lambda: night_pr(night, mine, branch)) and good
    publish(night)
    return bool(good)
