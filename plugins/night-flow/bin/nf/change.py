"""One branch's way from its review to merged into the night branch: review, push, PR, the CI
wait and the merge of that exact head."""

import collections

from . import agent, facts
from .outside import Stop
from .steps import STEPS

POLL = 30  # seconds between two looks at a PR's checks
CI_LIMIT = 3 * 60 * 60  # seconds a PR's checks may take before its ticket stops
MERGE_LOOKS = 10  # looks at a merged PR before GitHub must show it merged
WORKFLOWS = ".github/workflows/"  # the repo's CI, which only the owner changes
MAX_FIX_TRIES = 2  # review fix runs on one ticket before its findings stop it

# a branch to land: its ticket's number, worktree, branch, the night branch `base` it goes
# into, the PR's title and body, and the test agent's commits `written` (a git range, or "")
Change = collections.namedtuple("Change", "ticket wt branch base title body written")


def handoff(wt, name, text):
    path = wt / ".night-flow" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)


def no_workflows(night, change):
    """Stop when the branch changes a workflow: a PR's CI runs as that PR wrote it, so no
    review may approve an agent's change to one; the owner decides."""
    mine = night.repo.changed(change.wt, f"origin/{change.base}...HEAD")
    ci = [f for f in mine if f.startswith(WORKFLOWS)]
    if ci:
        raise Stop(f"an agent changed {', '.join(ci)}, and workflow changes are the owner's")


def look(night, change):
    """One ticket review agent run over the branch's whole change; return its findings, or
    stop unless it is done and committed nothing. A workflow change stops it first."""
    no_workflows(night, change)
    head = night.repo.head(change.wt)
    handoff(change.wt, "diff.patch", night.repo.diff(change.wt, f"origin/{change.base}") + "\n")
    listed = facts.fact_list(night.repo, change.wt, change.ticket, change.base, change.written)
    handoff(change.wt, facts.FACT_LIST, listed)
    answer = agent.run(night.outside, STEPS["review"], change.ticket, change.wt, night.folder)
    night.events.log(change.ticket, "reviewed", status=answer.status, cost=answer.cost)
    if answer.status != "done":
        raise Stop(answer.words)
    if night.repo.head(change.wt) != head:
        raise Stop("the ticket review agent committed, and a review commits nothing")
    return answer.findings


def numbered(findings):
    return "".join(f"{i}. {' '.join(f.split())}\n" for i, f in enumerate(findings, 1))


def fix(night, change, findings):
    """The review fix agent on `findings`; stop with its words unless it is done and left its
    worktree clean. It may commit nothing: the next review decides."""
    handoff(
        change.wt,
        "review-findings.md",
        f"# Review findings for #{change.ticket}\n\n" + numbered(findings),
    )
    answer = agent.run(night.outside, STEPS["fix"], change.ticket, change.wt, night.folder)
    night.events.log(change.ticket, f"review fix {answer.status}", cost=answer.cost)
    if answer.status != "done":
        raise Stop(answer.words)
    unclean = night.repo.unclean(change.wt, change.branch)
    if unclean:
        raise Stop(unclean)


def review(night, change):
    """The ticket review, and a fix of its findings then a review again, up to MAX_FIX_TRIES
    fixes; findings that survive them stop the ticket with the review's words."""
    findings, tries = look(night, change), 0
    while findings:
        if tries == MAX_FIX_TRIES:
            words = f"the ticket review's findings stand after {tries} fix tries:\n"
            raise Stop(words + numbered(findings))
        fix(night, change, findings)
        findings, tries = look(night, change), tries + 1


def finished(check):
    if check.get("__typename") == "StatusContext":
        return check.get("state") not in ("PENDING", "EXPECTED")
    return check.get("status") == "COMPLETED"


def passed(check):
    return check.get("conclusion") in ("SUCCESS", "NEUTRAL", "SKIPPED") or (
        check.get("state") == "SUCCESS"
    )


def ci_wait(night, pr, sha):
    """Wait until GitHub shows `pr` at head `sha` with at least one check, every check
    finished and no workflow run on `sha` still going. Red stops the ticket."""
    start = night.outside.now()
    while True:
        view = night.github.pr_state(pr)
        checks = view.get("statusCheckRollup") or []
        done = view.get("headRefOid") == sha and checks and all(map(finished, checks))
        if done and not night.github.runs_going(sha):
            red = [f"{c.get('name') or c.get('context')}" for c in checks if not passed(c)]
            if red:
                raise Stop(f"CI is red on {sha[:7]}: {', '.join(red)}")
            return
        if night.outside.now() - start > CI_LIMIT:
            raise Stop(f"CI on {sha[:7]} didn't finish in {CI_LIMIT // 60} minutes")
        night.outside.sleep(POLL)


def merge(night, pr, sha):
    """Merge `pr` at `sha`, then wait until GitHub shows it merged."""
    night.github.merge(pr, sha, night.method)
    for _ in range(MERGE_LOOKS):
        if night.github.pr_state(pr).get("state") == "MERGED":
            return
        night.outside.sleep(POLL)
    raise Stop(f"GitHub took the merge of {pr} but doesn't show it merged")


def land(night, change):
    """Take `change` from its review to merged; return its PR's URL. Raises Stop."""
    review(night, change)
    night.repo.push(change.wt, change.branch)
    sha = night.repo.head(change.wt)
    night.events.log(change.ticket, "pushed", branch=change.branch, head=sha[:7])
    pr = night.github.find_or_open_pr(change.branch, change.base, change.title, change.body)
    night.events.log(change.ticket, "PR opened", pr=pr)
    ci_wait(night, pr, sha)
    night.events.log(change.ticket, "CI green", head=sha[:7])
    merge(night, pr, sha)
    night.events.log(change.ticket, "merged", pr=pr)
    return pr
