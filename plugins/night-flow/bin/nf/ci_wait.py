"""The CI wait: what takes a PR at one exact head from open to merged, or to the reason it
can't be. A ticket's PR gets it whole; the night PR gets the same wait, without the merge."""

from .outside import Stop

POLL = 30  # seconds between two looks at a PR's checks
CI_LIMIT = 3 * 60 * 60  # seconds a PR's checks may take before its ticket stops
# seconds a PR may show no check that counts (counts()), and no run going, before that
NO_CHECK_LIMIT = 5 * 60
MERGE_LOOKS = 10  # looks at a merged PR before GitHub must show it merged
# seconds a PR's head waits for a run the PR itself started, which GitHub lists some seconds after
# the PR opens or a push: it never says that none will come, as in a repo with CI only on push
OWN_RUN_WAIT = 60
REBASE = ("BEHIND", "DIRTY")  # GitHub's merge states of a PR the script rebases
# a workflow run, or a check, that is over or that only a person's approval can start (a deploy to a
# protected environment): neither has anything more to say about the commit
SETTLED = ("completed", "waiting")


def going(run):
    """Whether a workflow `run` is still queued or in progress."""
    return run["status"] not in SETTLED


def of_a_pr(run):
    """Whether a pull request started the workflow `run`, and it did anything: a skipped one can
    end before GitHub lists the others the same PR event starts."""
    return run.get("event") == "pull_request" and run.get("conclusion") != "skipped"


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


def wait(night, branch, pr, sha, stale=()):
    """Wait until GitHub shows `pr`, of `branch`, at head `sha`: conflicting with its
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
            night.repo.still_ours(branch, sha)
        elif state == "DIRTY":  # GitHub runs no CI on a PR it can't merge
            return state, []
        shown = [c for c in view.get("statusCheckRollup") or [] if counts(c)]
        checks = [c for c in shown if c.get("detailsUrl") not in stale]
        done = at_sha and all(map(finished, checks)) and not any(map(going, runs))
        if slow or not at_sha:
            fresh = now()
        own = any(map(of_a_pr, runs)) or now() - fresh >= OWN_RUN_WAIT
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


def checked(night, n, branch, pr, sha):
    """CI's word on `pr` at `sha`, as wait gives it, after one re-run of the Actions runs
    that failed: a flaky check gets its second chance before any agent runs, also on a PR that
    is BEHIND its base (a conflict has no checks)."""
    state, red = wait(night, branch, pr, sha)
    if not red:
        return state, red
    rerun = night.github.rerun(red)
    if not rerun:
        return state, red
    night.events.log(n, "CI re-run", checks=", ".join(map(name, red)))
    return wait(night, branch, pr, sha, rerun)


def merge(night, branch, pr, sha):
    """Merge `pr`, of `branch`, at `sha`, then wait until GitHub shows it merged; return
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
                night.repo.still_ours(branch, sha)
            if view.get("mergeStateStatus") in REBASE:
                return view["mergeStateStatus"]
            raise
    for _ in range(MERGE_LOOKS):
        if night.github.pr_state(pr).get("state") == "MERGED":
            return ""
        night.outside.sleep(POLL)
    raise Stop(f"GitHub took the merge of {pr} but doesn't show it merged")
