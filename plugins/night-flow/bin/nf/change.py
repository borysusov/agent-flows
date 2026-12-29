"""One branch's way from its review to merged into the night branch: review, push, PR, the CI
wait (a re-run, then CI fix agents), and the merge of that exact head. Every agent commit made
after the branch's last approving review gets a delta review before the merge (P5)."""

import collections

from . import agent, facts, report
from .ci_wait import REBASE, checked, merge, name
from .events import read
from .outside import Stop
from .quiet import quiet
from .repo import HANDOFF
from .steps import CLEAN, COMMIT, NOTHING, OWNER_NOTES, STEPS

PR_BODY = "pr.md"  # in the handoff folder: the PR body the code agent wrote
WORKFLOWS = ".github/workflows/"  # the repo's CI, which only the owner changes

# a branch to land: its ticket's number, worktree, branch, the night branch `base` it goes
# into, the PR's title and the end of its body, and the test agent's commits `written` (a git
# range, or "")
Change = collections.namedtuple("Change", "ticket wt branch base title body written")
# what a delta review reads: `why` the commits since the branch's last approving review were
# made, and `shows`, the git commands (each its args) whose output shows only them
Delta = collections.namedtuple("Delta", "why shows")


def run(night, name, change, on=None, line="", facts=lambda answer: {}):
    """Run step `name`'s agent on `change`'s branch, its skill on `on` (its ticket, unless
    given): hand over the current list of notes when there is one, log its answer with its
    cost, its notes when it gave a list, an empty one too, and the `facts` of the answer the
    event keeps. Return the answer; raise Stop with the agent's words unless it is done, then
    unless git shows what the step leaves (STEPS)."""
    step, n, wt = STEPS[name], change.ticket, change.wt
    listed = report.current(read(night.folder, n))
    if listed:
        handoff(wt, OWNER_NOTES, "# The notes for the owner so far\n\n" + report.listed(listed))
    else:
        (wt / HANDOFF / OWNER_NOTES).unlink(missing_ok=True)
    head = night.repo.head(wt)
    answer = agent.run(night, step, n, wt, on or n, line)
    notes = {} if answer.notes is None else {"notes": answer.notes}
    event = {"review": "reviewed", "fix": f"review fix {answer.status}"}.get(name)
    event = event or f"{step.name} {answer.status}"
    night.events.log(n, event, **facts(answer), cost=answer.cost, **notes)
    if answer.status != "done":
        raise Stop(answer.words)
    committed = night.repo.head(wt) != head
    if step.leaves == NOTHING and committed:
        raise Stop(f"the {step.name} committed, and a review commits nothing")
    unclean = night.repo.unclean(wt, change.branch) if step.leaves in (CLEAN, COMMIT) else ""
    if unclean:
        raise Stop(unclean)
    if step.leaves == COMMIT and not committed:
        raise Stop(f"the {step.name} committed nothing: {answer.words}")
    return answer


def handoff(wt, name, text):
    path = wt / HANDOFF / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")


def no_workflows(night, change):
    """Stop when the branch changes a workflow: a PR's CI runs as that PR wrote it, so no
    review may approve an agent's change to one; the owner decides."""
    mine = night.repo.changed(change.wt, f"origin/{change.base}...HEAD")
    ci = [f for f in mine if f.startswith(WORKFLOWS)]
    if ci:
        raise Stop(f"an agent changed {', '.join(ci)}, and workflow changes are the owner's")


def seen(answer, head):
    """What a ticket review's event keeps of its `answer` on the commit `head`: `found` is the
    live screen's next step, a fix or the push."""
    found = answer.findings
    return {"status": answer.status, "found": len(found), "head": head[:7], "findings": found}


def look(night, change, delta=None):
    """One ticket review agent run over the branch's whole change, or for a `delta` (a Delta)
    over only its commits; return its findings, or stop unless it is done and committed
    nothing. A workflow change stops it first."""
    no_workflows(night, change)
    head = night.repo.head(change.wt)
    if delta:
        diff = "\n".join(night.repo.git(*args, cwd=change.wt) for args in delta.shows)
    else:
        diff = night.repo.diff(change.wt, f"origin/{change.base}")
    handoff(change.wt, "diff.patch", diff + "\n")
    listed = facts.fact_list(night.repo, change.wt, change.ticket, change.written)
    handoff(change.wt, facts.FACT_LIST, listed)
    found = run(night, "review", change, facts=lambda a: seen(a, head)).findings
    night.repo.undo(change.wt)  # what its test run rewrote, such as a snapshot
    return found


def numbered(findings):
    return "".join(f"{i}. {' '.join(f.split())}\n" for i, f in enumerate(findings, 1))


def left(findings, answer):
    """What a fix agent's `answer` says it didn't fix of `findings`: each finding's own text,
    for its number, and why."""
    said = dict(enumerate(findings, 1))
    return [
        {"finding": said.get(x.get("finding"), f"finding {x.get('finding')}"), "why": x.get("why")}
        for x in answer.left
    ]


def fix(night, change, findings):
    """The review fix agent on `findings`; stop with its words unless it is done and left its
    worktree clean. It may commit nothing: the next review decides."""
    handoff(
        change.wt,
        "review-findings.md",
        f"# Review findings for #{change.ticket}\n\n" + numbered(findings),
    )
    run(night, "fix", change, facts=lambda a: {"findings": findings, "left": left(findings, a)})


def review(night, change, delta=None):
    """The ticket review, a delta review for a `delta`, and a fix of its findings then a
    review again, up to maxFixTries fixes; findings that survive them stop the ticket with
    the review's words."""
    if delta:  # a first look at these commits, not a second look at older findings
        (change.wt / HANDOFF / "review-findings.md").unlink(missing_ok=True)
        handoff(change.wt, "delta.md", delta.why)
    findings, tries = look(night, change, delta), 0
    while findings:
        if tries == night.config["maxFixTries"]:
            words = f"the ticket review's findings stand after {tries} fix tries:\n"
            raise Stop(words + numbered(findings))
        fix(night, change, findings)
        findings, tries = look(night, change, delta), tries + 1


def ci_fix(night, change, red):
    """The CI fix agent on the `red` checks, with their failed logs; stop unless it is done,
    clean and committed. Return the Delta of its commits."""
    head, names = night.repo.head(change.wt), ", ".join(map(name, red))
    logs = "".join(f"## {name(c)}\n\n{night.github.failed_log(c)}\n\n" for c in red)
    handoff(change.wt, "ci.log", logs)
    line = (
        f"Required CI checks ({names}) failed on this branch, also after a re-run. "
        "The failing logs are in `.night-flow/ci.log`."
    )
    answer = run(night, "ci-fix", change, line=line)
    why = (
        "# A delta review\n\n`diff.patch` holds only the CI fix agent's commits since this "
        f"branch's last approving review, made to turn {names} green. The agent said:\n\n"
        f"{answer.words}\n"
    )
    return Delta(why, [("diff", f"{head}..HEAD")])


def rewritten(night, change, onto):
    """The test agent's commits `written` as the rebase onto `onto` replayed them: as many of
    the rebased branch's first commits, as git replays them in order."""
    k = int(night.repo.git("rev-list", "--count", change.written, cwd=change.wt))
    mine = night.repo.git("rev-list", "--reverse", f"{onto}..HEAD", cwd=change.wt).split()
    return f"{onto}..{[onto, *mine][min(k, len(mine))]}"


def resolve(night, change, onto, conflicts):
    """The rebase agent on the rebase the script started onto `onto`, stopped on `conflicts`;
    stop unless it is done, finished the rebase, left a clean worktree and the branch sits on
    `onto`."""
    line = (
        f"night-flow started rebasing this branch ({change.branch}) onto origin/{change.base}; "
        f"it stopped on conflicts in: {', '.join(conflicts) or 'files git did not list'}."
    )
    run(night, "rebase", change, line=line)
    if night.repo.git("rev-list", "--count", f"HEAD..{onto}", cwd=change.wt) != "0":
        raise Stop(f"the rebase agent finished, but {change.branch} isn't on {onto[:7]}")


def rebase(night, change):
    """Rebase the branch onto the night branch as origin has it now; a conflict goes to the
    rebase agent, whose resolution gets a delta review. Return the change with its test
    agent's commits as they are on the rebased branch."""
    old, onto = night.repo.head(change.wt), night.repo.fetch(change.base)
    conflicts = night.repo.rebase(change.wt, onto)
    at = {} if conflicts else {"head": night.repo.head(change.wt)[:7]}
    night.events.log(change.ticket, "rebased", onto=onto[:7], conflicts=conflicts or [], **at)
    if conflicts is not None:
        resolve(night, change, onto, conflicts)
    change = change._replace(written=rewritten(night, change, onto) if change.written else "")
    if conflicts is not None:
        why = (
            "# A delta review\n\nnight-flow rebased this branch onto the night branch, and the "
            f"rebase agent resolved its conflicts in: {', '.join(conflicts)}. `diff.patch` "
            "starts with git's range-diff of the branch's commits before and after the "
            "rebase, then the diff of any commit since: review only those changes.\n"
        )
        done = night.repo.head(change.wt)
        pairs = ("range-diff", "--creation-factor=100", onto, old, done)
        review(night, change, Delta(why, [pairs, ("diff", f"{done}..HEAD")]))
    return change


def take(night, tries, kind, words):
    """Take a try of `kind` from the ticket's `tries` (a Counter), up to maxFixTries of each
    kind; none left, stop with `words`."""
    most = night.config["maxFixTries"]
    if tries[kind] == most:
        raise Stop(f"{words} after {most} {kind} tries")
    tries[kind] += 1


def body(change):
    """The body of `change`'s PR: what its code agent wrote for it (pr.md), made harmless, then
    `change`'s own."""
    path = change.wt / HANDOFF / PR_BODY
    said = path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else ""
    whole = f"{report.cut(quiet(said), 'too long for a PR body')}\n\n" if said else ""
    return whole + change.body


def land(night, change, delta=None):
    """Take `change` from its review to merged; return its PR's URL. Red CI after its re-run
    goes to a CI fix agent, within the fix budget. A branch of an agent's fix commits alone
    gives their `delta` (a Delta) for a delta review instead of the whole review. Raises
    Stop."""
    review(night, change, delta)
    pr, tries = "", collections.Counter()
    while True:
        night.repo.push(change.wt, change.branch)
        sha = night.repo.head(change.wt)
        night.events.log(change.ticket, "pushed", branch=change.branch, head=sha[:7])
        if not pr:
            into = (change.branch, change.base, change.title, body(change))
            pr = night.github.find_or_open_pr(*into)
            night.events.log(change.ticket, "PR opened", pr=pr)
        state, red = checked(night, change.ticket, change.branch, pr, sha)
        if not red and state not in REBASE:
            night.events.log(change.ticket, "CI green", head=sha[:7])
            state = merge(night, change.branch, pr, sha)
            if not state:
                night.events.log(change.ticket, "merged", pr=pr)
                return pr
        if state in REBASE:
            take(night, tries, "rebase", f"GitHub still shows {pr} {state} against {change.base}")
            change = rebase(night, change)
        elif red:
            names = ", ".join(map(name, red))
            night.events.log(change.ticket, "CI red", head=sha[:7], checks=names)
            take(night, tries, "CI fix", f"CI is still red on {sha[:7]} ({names})")
            review(night, change, ci_fix(night, change, red))
