"""One branch's way from its review to merged into the night branch: review, push, PR, the CI
wait (a re-run, then CI fix agents), and the merge of that exact head. Every agent commit made
after the branch's last approving review gets a delta review before the merge (P5)."""

import collections

from . import agent, facts, github, report
from .events import read
from .outside import Stop
from .quiet import quiet
from .repo import HANDOFF
from .steps import OWNER_NOTES, STEPS

POLL = 30  # seconds between two looks at a PR's checks
CI_LIMIT = 3 * 60 * 60  # seconds a PR's checks may take before its ticket stops
# seconds a PR may show no check that counts (counts()), and no run going, before that
NO_CHECK_LIMIT = 5 * 60
MERGE_LOOKS = 10  # looks at a merged PR before GitHub must show it merged
# seconds a PR's head waits for a run the PR itself started, which GitHub lists some seconds after
# the PR opens or a push: it never says that none will come, as in a repo with CI only on push
OWN_RUN_WAIT = 60
PR_BODY = "pr.md"  # in the handoff folder: the PR body the code agent wrote
WORKFLOWS = ".github/workflows/"  # the repo's CI, which only the owner changes
REBASE = ("BEHIND", "DIRTY")  # GitHub's merge states of a PR the script rebases

# a branch to land: its ticket's number, worktree, branch, the night branch `base` it goes
# into, the PR's title and the end of its body, and the test agent's commits `written` (a git
# range, or "")
Change = collections.namedtuple("Change", "ticket wt branch base title body written")
# what a delta review reads: `why` the commits since the branch's last approving review were
# made, and `shows`, the git commands (each its args) whose output shows only them
Delta = collections.namedtuple("Delta", "why shows")


def run(night, name, n, wt, line=""):
    """Run step `name`'s agent on `n` in `wt`, with `n`'s current list of notes as a handoff
    file when it has any; return its Answer."""
    listed = report.current([e for e in read(night.folder) if e["ticket"] == n])
    if listed:
        handoff(wt, OWNER_NOTES, "# The notes for the owner so far\n\n" + report.listed(listed))
    else:
        (wt / HANDOFF / OWNER_NOTES).unlink(missing_ok=True)
    return agent.run(night, STEPS[name], n, wt, line)


def ran(night, n, event, answer, **facts):
    """Log `event` of an agent run on `n` with its cost and `facts`, and its notes when
    it gave a list, an empty one too."""
    said = {} if answer.notes is None else {"notes": answer.notes}
    night.events.log(n, event, **facts, cost=answer.cost, **said)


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
    listed = facts.fact_list(night.repo, change.wt, change.ticket, change.base, change.written)
    handoff(change.wt, facts.FACT_LIST, listed)
    answer = run(night, "review", change.ticket, change.wt)
    found = len(answer.findings or [])  # the live screen's next step: a fix, or the push
    said = {"status": answer.status, "found": found, "head": head[:7], "findings": answer.findings}
    ran(night, change.ticket, "reviewed", answer, **said)
    if answer.status != "done":
        raise Stop(answer.words)
    if night.repo.head(change.wt) != head:
        raise Stop("the ticket review agent committed, and a review commits nothing")
    night.repo.undo(change.wt)  # what its test run rewrote, such as a snapshot
    return answer.findings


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
    answer = run(night, "fix", change.ticket, change.wt)
    unfixed = left(findings, answer)
    event = f"review fix {answer.status}"
    ran(night, change.ticket, event, answer, findings=findings, left=unfixed)
    done_and_clean(night, change, answer)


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


def done_and_clean(night, change, answer):
    """Stop with the agent's words unless it is done, then unless its worktree is clean."""
    if answer.status != "done":
        raise Stop(answer.words)
    unclean = night.repo.unclean(change.wt, change.branch)
    if unclean:
        raise Stop(unclean)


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
    answer = run(night, "ci-fix", change.ticket, change.wt, line)
    ran(night, change.ticket, f"CI fix agent {answer.status}", answer)
    done_and_clean(night, change, answer)
    if night.repo.head(change.wt) == head:
        raise Stop(f"the CI fix agent committed nothing: {answer.words}")
    why = (
        "# A delta review\n\n`diff.patch` holds only the CI fix agent's commits since this "
        f"branch's last approving review, made to turn {names} green. The agent said:\n\n"
        f"{answer.words}\n"
    )
    return Delta(why, [("diff", f"{head}..HEAD")])


def finished(check):
    if check.get("__typename") == "StatusContext":
        return check.get("state") not in ("PENDING", "EXPECTED")
    return check.get("status") == "COMPLETED"


def passed(check):
    return "SUCCESS" in (check.get("conclusion"), check.get("state"))


def name(check):
    return check.get("name") or check.get("context")


def approval(check):
    """Whether `check` waits for a person's approval, such as a deploy's."""
    return check.get("status") == "WAITING"


def counts(check):
    """Whether `check` is one a PR's CI is read from: not one that waits for an approval, nor one
    that ended with no verdict. A skipped check never ran; a neutral one, an app's advice say,
    ran but claims no pass. Neither holds a merge, and neither alone shows that anything was
    tested."""
    return not approval(check) and check.get("conclusion") not in ("SKIPPED", "NEUTRAL")


def ci_wait(night, change, pr, sha, stale=()):
    """Wait until GitHub shows `pr`, of `change`'s branch, at head `sha`: conflicting with its
    base, or with at least one check that counts (counts(); one whose link is in `stale`, re-run
    since, doesn't), every such check finished and no workflow run on `sha` still going.
    Checks are listed per commit, so a push's can have finished before the PR's own CI starts: with
    no run on `sha` that a PR started, that answer waits until OWN_RUN_WAIT after the first look.
    What it shows for another head is about an older push, or someone else's, which stops the
    ticket. Return (its merge state, the checks that failed); checks that don't finish in CI_LIMIT
    stop the ticket, and so does a PR that shows none for NO_CHECK_LIMIT while GitHub lists no run
    on `sha` going: a run that waits for a machine is listed. A look that waited out a failure
    starts those two times again. The words of the two stops name no commit, so the same stop on the
    next ticket stops the night."""
    now = night.outside.now
    start = quiet = fresh = now()  # since when: it waits, no check counts, it is at `sha`
    while True:
        asked = now()
        runs = night.github.runs(sha)  # before the checks: one that ends in between shows there
        view = night.github.pr_state(pr)
        slow = now() - asked >= POLL
        state = view.get("mergeStateStatus")
        at_sha = view.get("headRefOid") == sha
        if not at_sha:
            night.repo.still_ours(change.branch, sha)
        elif state == "DIRTY":  # GitHub runs no CI on a PR it can't merge
            return state, []
        shown = [c for c in view.get("statusCheckRollup") or [] if counts(c)]
        checks = [c for c in shown if c.get("detailsUrl") not in stale]
        done = at_sha and all(map(finished, checks)) and not any(map(github.going, runs))
        if slow or not at_sha:
            fresh = now()
        own = any(map(github.of_a_pr, runs)) or now() - fresh >= OWN_RUN_WAIT
        if done and checks and own:
            return state, [c for c in checks if not passed(c)]
        if shown or not done or slow:
            quiet = now()
        if now() - quiet >= NO_CHECK_LIMIT:
            raise Stop(
                f"no check passed or failed on the PR in {NO_CHECK_LIMIT // 60} minutes (a "
                "skipped or neutral one says neither), and GitHub lists no workflow run going "
                "for it: nothing merges without a check that passed"
            )
        if now() - start > CI_LIMIT:
            raise Stop(f"CI didn't finish in {CI_LIMIT // 60} minutes")
        night.outside.sleep(POLL)


def checked(night, change, pr, sha):
    """CI's word on `pr` at `sha`, as ci_wait gives it, after one re-run of the Actions runs
    that failed: a flaky check gets its second chance before any agent runs."""
    state, red = ci_wait(night, change, pr, sha)
    if state in REBASE or not red:
        return state, red
    rerun = night.github.rerun(red)
    if not rerun:
        return state, red
    night.events.log(change.ticket, "CI re-run", checks=", ".join(map(name, red)))
    return ci_wait(night, change, pr, sha, rerun)


def merge(night, change, pr, sha):
    """Merge `pr`, of `change`'s branch, at `sha`, then wait until GitHub shows it merged; return
    "", or GitHub's merge state when it refused for one the script rebases. A merge that failed is
    looked up first: one that landed and errored is merged, and someone else's push stops the
    ticket. So does another refusal, in GitHub's words: a rule is GitHub's to apply, not the
    script's to read."""
    try:
        night.github.merge(pr, sha, night.method)
    except Stop:
        view = night.github.settled(pr)
        if view.get("state") != "MERGED":
            if view.get("headRefOid") != sha:
                night.repo.still_ours(change.branch, sha)
            if view.get("mergeStateStatus") in REBASE:
                return view["mergeStateStatus"]
            raise
    for _ in range(MERGE_LOOKS):
        if night.github.pr_state(pr).get("state") == "MERGED":
            return ""
        night.outside.sleep(POLL)
    raise Stop(f"GitHub took the merge of {pr} but doesn't show it merged")


def first(night, wt, onto, k):
    """The first `k` commits of the branch in `wt` after `onto`, as a git range."""
    mine = night.repo.git("rev-list", "--reverse", f"{onto}..HEAD", cwd=wt).split()
    return f"{onto}..{[onto, *mine][min(k, len(mine))]}"


def rewritten(night, change, onto):
    """The test agent's commits `written` as the rebase onto `onto` replayed them: as many of
    the rebased branch's first commits, as git replays them in order."""
    k = int(night.repo.git("rev-list", "--count", change.written, cwd=change.wt))
    return first(night, change.wt, onto, k)


def resolve(night, change, onto, conflicts):
    """The rebase agent on the rebase the script started onto `onto`, stopped on `conflicts`;
    stop unless it is done, finished the rebase, left a clean worktree and the branch sits on
    `onto`."""
    line = (
        f"night-flow started rebasing this branch ({change.branch}) onto origin/{change.base}; "
        f"it stopped on conflicts in: {', '.join(conflicts) or 'files git did not list'}."
    )
    answer = run(night, "rebase", change.ticket, change.wt, line)
    ran(night, change.ticket, f"rebase agent {answer.status}", answer)
    done_and_clean(night, change, answer)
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


def tried(events):
    """The fix tries of each kind a ticket's `events` show taken, as land() counts them."""
    tries = collections.Counter()
    for e in events:
        if e["event"].startswith(STEPS["ci-fix"].name):
            tries["CI fix"] += 1
        tries["rebase"] += e["event"] == "rebased"
    return tries


def body(change):
    """The body of `change`'s PR: what its code agent wrote for it (pr.md), made harmless, then
    `change`'s own."""
    path = change.wt / HANDOFF / PR_BODY
    said = path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else ""
    whole = f"{report.cut(quiet(said), 'too long for a PR body')}\n\n" if said else ""
    return whole + change.body


def land(night, change, pr=None, tries=None, delta=None):
    """Take `change` from its review to merged; return its PR's URL. Red CI after its re-run
    goes to a CI fix agent, within the fix budget. A resumed night gives its open PR `pr`,
    whose pushed head had its review, and the fix `tries` (a Counter) already taken; a branch
    of an agent's fix commits alone gives their `delta` (a Delta) for a delta review instead
    of the whole review. Raises Stop."""
    if not pr:
        review(night, change, delta)
    tries = tries or collections.Counter()
    while True:
        night.repo.push(change.wt, change.branch)
        sha = night.repo.head(change.wt)
        night.events.log(change.ticket, "pushed", branch=change.branch, head=sha[:7])
        if not pr:
            into = (change.branch, change.base, change.title, body(change))
            pr = night.github.find_or_open_pr(*into)
            night.events.log(change.ticket, "PR opened", pr=pr)
        state, red = checked(night, change, pr, sha)
        if not red and state not in REBASE:
            night.events.log(change.ticket, "CI green", head=sha[:7])
            state = merge(night, change, pr, sha)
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
