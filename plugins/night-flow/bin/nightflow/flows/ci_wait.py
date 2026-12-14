"""The CI wait: takes a ticket's PR from open to merged, or to the reason it can't be."""

import dataclasses
import re

from ..core import (
    CI_TIMEOUT,
    GREEN_POLLS,
    MERGE_TRIES,
    METHOD_REFUSED,
    MOVED,
    POLL,
    SLOW_CALL,
    STALL_LIMIT,
)
from ..folder.night_log import WAITING_FOR_CI
from ..github.issues import body_hash
from ..github.repo_facts import pr_checks, runs_going
from ..kinds import StopKind
from ..stops import GitHubDown, NetworkError, Reason, Stopped
from ..text import clip, names, pr_number, pr_repo, run_ids, who
from .ticket_branch import foreign

__all__ = ["CiWait", "Gates", "Tell", "WaitPr"]


# GitHub refusing a merge for a conflict, which a rebase onto the PR's target fixes: a PR it
# calls not mergeable before it marks it as conflicting (#196), or gh's "the merge commit
# cannot be cleanly created"
CONFLICTS = re.compile(r"is not mergeable|cannot be cleanly created", re.I)
# GitHub refusing a PR behind its target under strict "up to date" rules (#471), in gh's
# words or the merge's: another PR merged first, and a rebase fixes it
BEHIND = re.compile(r"not up to date with the base|head branch is out of date", re.I)
# gh's refusal of a PR a ruleset or branch protection blocks (#489): no rebase fixes it
POLICY = re.compile(r"policy prohibits the merge", re.I)
# gh's own marks around a refusal it makes before it merges: its "X " and its advice for a
# person at a terminal (`--auto`, `--admin`), which is no part of GitHub's reason
GH_ADVICE = re.compile(r"^X |\n+To (have|use) [^\n]*`--(auto|admin)` flag\.", re.M)


def rebase_for(refused):
    """The Conflict a rebase fixes for GitHub's merge refusal `refused`: a PR behind its base,
    or a conflict; None for a rule that blocks the merge, or any other refusal."""
    if not refused or POLICY.search(refused):
        return None
    if BEHIND.search(refused):
        return Conflict(behind=True)
    return Conflict() if CONFLICTS.search(refused) else None


# -- what it is given ---------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class WaitPr:
    """The PR the wait is about."""

    url: str
    issue: object  # the ticket's number ("night" for the night's fix)
    snapshot: str  # the hash of the issue's text as the night started (None: nothing to check)


@dataclasses.dataclass(frozen=True)
class Gates:
    """What a merge goes by. `no_ci_wait` is passed in, not imported from core like the other
    timings, so a test can shorten it (flow.no_ci_wait)."""

    required: list  # checks a ruleset, protection or requiredChecks name, on top of Actions (#382)
    no_ci_wait: int  # seconds a head commit may show no check at all
    methods: object  # the night's MergeMethods; None: the night PR, which is never merged (#440)


@dataclasses.dataclass(frozen=True)
class Tell:
    """Where the wait says what happens."""

    note: object  # note(text, warn=False, kind=None): a log line that shows on the board too
    log: object  # log(text): a log line only
    doing: object  # doing(text): the board's line for the ticket now
    outside: object  # outside(checks): the checks outside the gate, for the report
    # merging(inside): its merge call starts (True) or ends (False), an error too; one a stop
    # cut short stays inside, so the stop reads the PR before it records the ticket (#504)
    merging: object = lambda inside: None


# -- what it returns: one of these ---------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Merged:
    """The PR merged."""


@dataclasses.dataclass(frozen=True)
class Green:
    """The PR's gating checks passed, and it is not merged: the night PR (#440)."""


@dataclasses.dataclass(frozen=True)
class Conflict:
    """The PR conflicts with the night branch, or is `behind` it where a rule asks for
    up-to-date branches (#471): a rebase fixes both, but only a conflict is a rebase try."""

    behind: bool = False


@dataclasses.dataclass(frozen=True)
class Red:
    """The gating checks still failed: after one re-run, or with none to re-run or taken."""

    failed: list  # those checks


@dataclasses.dataclass(frozen=True)
class Stop:
    """The ticket stops, with `reason` (a Reason)."""

    reason: Reason


# -- what one look decides besides a result (none: look again after a poll) -------------
@dataclasses.dataclass(frozen=True)
class Rerun:
    """Re-run the `failed` checks' runs."""

    failed: list


@dataclasses.dataclass(frozen=True)
class MergeNow:
    """Merge head commit `sha`."""

    sha: str


@dataclasses.dataclass(frozen=True)
class NoCi:
    """No check showed on head commit `sha` in time."""

    sha: str


@dataclasses.dataclass
class Watch:
    """What the wait knows between looks at the PR. Not frozen: a look changes its own copy()
    field by field."""

    url: str  # the PR
    own: list  # the head commits night-flow pushed (None: any head)
    deadline: float  # the CI timeout, per wait
    seen: float  # when this head commit was first seen
    since: float  # when the PR last changed
    sha: str = None  # the head commit the rest is about
    rerun: bool = False  # its failed checks were re-run once
    stale: dict = dataclasses.field(default_factory=dict)  # re-run links -> names: don't count
    greens: int = 0  # looks in a row it was green
    counted_green: bool = False  # this look counted green (each look sets it anew)
    held: str = None  # what held the last look back from green: runs still going (#362)
    merges: int = 0  # merge calls on this head commit
    refused: str = None  # GitHub's last reason for refusing a merge
    last: tuple = None  # what the PR looked like, to see a stall
    outside: list = dataclasses.field(default_factory=list)  # outside checks: shown, not gating
    doing: str = ""  # what the board shows

    def copy(self):
        """A copy a look changes: a look that fails on the network leaves this one as it was."""
        return dataclasses.replace(self, stale=dict(self.stale))

    def skip(self, seconds):
        """This watch with `seconds` of waiting for GitHub left out of its clocks: GitHub
        down is no slow CI (#447)."""
        if not seconds:
            return self
        return dataclasses.replace(
            self,
            deadline=self.deadline + seconds,
            seen=self.seen + seconds,
            since=self.since + seconds,
        )


class CiWait:
    """Takes a ticket's PR from open to merged, or to the reason it can't be: one look at the
    PR per poll, its failed Actions checks re-run once their runs finish, and the merge once
    its gating checks are green on GREEN_POLLS looks in a row. Given GitHub, a clock (now(),
    sleep()), a Tell and a `stopping()` check (Ctrl+C)."""

    def __init__(self, github, clock, tell, stopping):
        self.github, self.clock, self.tell, self.stopping = github, clock, tell, stopping

    def run(self, pr, gates, own=None, settle=False):
        """Wait for the checks on the head commit of `pr` (a WaitPr) by `gates` (Gates), and
        merge it once they pass. `own`: the head commits night-flow pushed (None: any head);
        another head is a person's, and the PR never merges. `settle`: a poll first (after a
        rebase for a conflict, or one that moved the branch, GitHub may still say dirty).
        Return Merged (Green when `gates` has no merge methods: #440), Conflict, Red or Stop.
        Raises Stopped on Ctrl+C, and GitHubDown once GitHub didn't answer for its whole
        outage wait."""
        now = self.clock.now()
        watch = Watch(pr.url, own, deadline=now + CI_TIMEOUT, seen=now, since=now)
        if settle:
            self.clock.sleep(POLL)
        while True:
            if self.stopping():  # Ctrl+C or a crash: this ticket is already marked stopped
                raise Stopped
            if self.clock.now() >= watch.deadline:  # no look once the wait is over
                return timed_out(pr.url, watch.held)
            waited = self.github.waited()
            try:  # a closed lid or a drop: look again, until CI_TIMEOUT (#290)
                watch, result = self.look(watch, pr, gates)
            except GitHubDown:  # waited out for an hour already: the ticket stops (#447)
                raise
            except NetworkError as e:  # the look didn't happen: the watch stays as it was
                watch = watch.skip(self.github.waited() - waited)
                self.offline(pr.url, e)
                continue
            if result is not None:
                return result
            outside = ", ".join(f"{c} {b}" for c, b in watch.outside)
            self.tell.doing(watch.doing + (f" (not gating: {outside})" if outside else ""))
            self.clock.sleep(POLL)

    def look(self, watch, pr, gates):
        """One look: what GitHub says, the table's decision, and its re-run or merge. Return
        (the watch after it, a result or None). A NetworkError on any call throws. A wait
        for GitHub during it doesn't count against the CI timeout (#447)."""
        asked, waited = self.clock.now(), self.github.waited()
        v = self.github.json(
            "pr",
            "view",
            pr.url,
            "--json",
            "state,mergeStateStatus,mergeable,headRefOid,statusCheckRollup",
        )
        now = self.clock.now()
        watch = watch.skip(self.github.waited() - waited)
        after, action = decide(watch, v, now, now - asked, gates)
        # the run list is asked only of a red look to re-run, or a green one
        held = None
        # a Red before any re-run: a check with no run to re-run (#383)
        if isinstance(action, Rerun) or (isinstance(action, Red) and not after.rerun):
            running = self.failed_run_going(pr.url, after.sha, action.failed)
        else:
            held = self.still_running(pr.url, after.sha) if after.counted_green else None
            running = held is not None
        if running:  # the same look again, with a run still going
            after, action = decide(watch, v, now, now - asked, gates, running=True)
        if held:
            after.doing += f" ({held})"
            after.held = held
        if after.outside != watch.outside:  # outside checks: in the report
            self.tell.outside([f"{c} ({b})" for c, b in after.outside])
        if isinstance(action, Rerun):
            return after, None if self.rerun(pr.url, action.failed) else Red(action.failed)
        if isinstance(action, MergeNow):
            if gates.methods is None:  # the night PR: the owner merges it
                return after, Green()
            return self.merge(after, pr, gates.methods, action.sha)
        if isinstance(action, NoCi):
            return after, self.no_ci(pr, gates.no_ci_wait)
        return after, action

    def still_running(self, url, sha):
        """What holds a green look of the PR at `url` back, for the board, or None: a workflow
        run for head commit `sha` that hasn't finished (a job with `needs:` shows its check only
        once the job it waits on is done), or a run list that can't be read (#362). A
        NetworkError throws: the look didn't happen."""
        going, error = self.read_runs(url, sha)
        if error:
            self.tell.log(f"{url}: can't read the workflow runs, not green yet ({error})")
            return "can't read the workflow runs"
        return f"still running: {', '.join(r['name'] for r in going)}" if going else None

    def read_runs(self, url, sha):
        """(the workflow runs for head commit `sha` of the PR at `url` that haven't finished,
        None), or (None, why the run list can't be read). A NetworkError throws."""
        try:
            return runs_going(pr_repo(url), sha, self.github), None
        except NetworkError:
            raise
        except (RuntimeError, ValueError) as e:  # gh failed, or its answer isn't JSON
            return None, clip(str(e), 120)

    def failed_run_going(self, url, sha, failed):
        """Whether a run of the `failed` checks on head commit `sha` hasn't finished: GitHub
        refuses to re-run it until then (#380). With a failed check that has no run (a status,
        another app's), any run for `sha` going counts: the CI fix waits for its log. A run
        list that can't be read is no answer, so the checks go on as red. A NetworkError
        throws: the look didn't happen."""
        going, error = self.read_runs(url, sha)
        if error:
            self.tell.log(f"{url}: can't read the workflow runs, not waiting for them ({error})")
            return False
        if any(not run_ids([c]) for c in failed):
            return bool(going)
        return bool({str(r["id"]) for r in going} & set(run_ids(failed)))

    def rerun(self, url, failed):
        """Re-run the `failed` checks' runs once. Return whether GitHub took it: a re-run it
        refuses is no re-run, so the checks are red (#380), also when it took the re-run of
        another of their runs first: the CI fix then starts while that one runs again. A
        NetworkError throws: the look didn't happen."""
        for run_id in run_ids(failed):
            try:
                self.github.gh("run", "rerun", run_id, "--failed")
            except NetworkError:
                raise
            except RuntimeError as e:
                why = clip(str(e).split(" failed: ", 1)[-1], 120)
                self.tell.note(f"{url} CI red ({names(failed)}), GitHub refused the re-run: {why}")
                return False
        # no gap yet: a red the re-run turns green was a flaky test (#248)
        self.tell.note(f"{url} CI red ({names(failed)}), re-running once")
        return True

    def no_ci(self, pr, no_ci_wait):
        """No check showed on the head commit within `no_ci_wait`, and none is required: night-flow
        merges only what CI checked (#262)."""
        self.tell.note(
            f"{who(pr.issue)} no CI checks ran on {pr.url}", warn=True, kind=StopKind.NO_CI
        )
        return Stop(
            Reason(
                StopKind.NO_CI,
                f"no CI checks ran on {pr.url} within {no_ci_wait // 60} minutes: night-flow "
                "merges only what CI checked; check that the repo's CI runs on pull requests "
                "into night/**",
            )
        )

    def offline(self, url, error):
        """A GitHub call still failed on the network after its tries: log it, show it on the
        board, and wait a poll before the next look (#290)."""
        self.tell.log(f"{url}: GitHub out of reach, waiting for GitHub ({clip(str(error), 120)})")
        self.tell.doing(f"waiting for GitHub on PR {pr_number(url)}")
        self.clock.sleep(POLL)

    def merge(self, watch, pr, methods, sha):
        """The checks passed: merge, unless the ticket's issue changed meanwhile (a stop).
        Return (watch, a result or None) as GitHub's answer decides."""
        edited = self.issue_changed(pr)
        if edited is not None:
            return watch, Stop(edited)
        self.tell.merging(True)
        try:
            refused = self.merge_call(pr.url, methods, sha)
        except Stopped:  # cut short: it stays inside, for the stop to read the PR (#504)
            raise
        except BaseException:
            self.tell.merging(False)
            raise
        self.tell.merging(False)
        if refused:
            # one a rebase fixes is a conflict, which the rebase that follows logs and handles:
            # no gap of its own (#227)
            kind = None if rebase_for(refused) else StopKind.UNMERGED
            self.tell.note(f"{pr.url} merge refused: {refused}", warn=True, kind=kind)
        return after_merge(watch, refused)

    def issue_changed(self, pr):
        """Before the merge: a stop if the ticket's issue text changed after the night's
        snapshot (the ticket was built from the old text), else None (#146)."""
        if not isinstance(pr.issue, int) or not pr.snapshot:
            return None
        body = self.github.json("issue", "view", str(pr.issue), "--json", "body")["body"]
        if body_hash(body) == pr.snapshot:
            return None
        return Reason(
            StopKind.EDITED, f"{pr.url} not merged: the issue changed while the ticket ran"
        )

    def merge_call(self, url, methods, sha):
        """Merge the PR, only if its head is still `sha`, by the first method the repo allows
        (rebase, then squash, then a merge commit). Return None, or GitHub's reason it refused.
        A NetworkError throws: the merge may have gone through, so it is no refusal."""
        method = methods[0]
        while True:
            try:
                self.github.gh(
                    "pr",
                    "merge",
                    url,
                    f"--{method}",
                    "--match-head-commit",
                    sha,
                    safe_to_repeat=False,
                )
                return None
            except NetworkError:  # it may have gone through: the next look tells
                raise
            except RuntimeError as e:
                error = GH_ADVICE.sub("", str(e).split(" failed: ", 1)[-1]).strip()
            next_method = methods.refused(method) if METHOD_REFUSED.search(error) else None
            if next_method is None:
                return clip(error)
            if next_method != method:
                self.tell.log(
                    f"GitHub refused {method} merging here: night PRs merge with {next_method}"
                )
            method = next_method


# -- the decision table: one look, no call out -----------------------------------------
def decide(watch, v, now, took, gates, running=False):
    """One look at the PR (`v`, `gh pr view` at `now`, which took `took` seconds), decided
    by `gates`; `running`: a workflow run the look depends on hasn't finished: on a green look
    any run for the head commit, so it is not green; on a red one a failed check's run, so it
    isn't re-run yet. Return (the watch after it, the action): a result, Rerun, MergeNow, NoCi,
    or None to look again. It calls nothing outside and leaves `watch` as it was: its helpers
    below change only decide()'s own copy of it."""
    s = watch.copy()
    s.counted_green = False
    if took > SLOW_CALL:  # a rate-limit wait: the PR wasn't watched meanwhile
        s.last = None
    ended = wait_ended(s, v, now)
    if ended is not None:
        return s, ended
    s.held = None
    head = v.get("headRefOid")
    if head != s.sha:  # a new head commit: its checks start from nothing
        s = dataclasses.replace(
            s, sha=head, seen=now, greens=0, merges=0, rerun=False, refused=None
        )
    gate, s.outside = gating(s.stale, v, gates)
    failed = [c for c in gate if c["bucket"] in ("fail", "cancel")]
    if failed:
        return s, red(s, failed, running)
    return s, not_red(s, v, now, gate, gates, running)


def wait_ended(s, v, now):
    """The result that ends the wait whatever the checks say, or None: the PR merged, closed,
    conflicts, the wait timed out, or a person pushed its head."""
    url = s.url
    if v["state"] == "MERGED":
        return Merged()
    if v["state"] == "CLOSED":
        return Stop(Reason(StopKind.CLOSED, f"{url} was closed without merging"))
    # a draft's merge state is DRAFT, never DIRTY: its `mergeable` tells (#440)
    if v["mergeStateStatus"] == "DIRTY" or v.get("mergeable") == "CONFLICTING":
        return Conflict()
    if now >= s.deadline:
        return timed_out(url, s.held)
    head = v.get("headRefOid")
    if s.own is not None and head and head not in s.own:
        return Stop(foreign(url, head))
    return None


def gating(stale, v, gates):
    """(the checks that gate the merge, the others as (name, bucket)): every Actions check,
    and the required ones whatever app runs them (#382); a `stale` one (re-run) doesn't count."""
    every = [c for c in pr_checks(v.get("statusCheckRollup")) if c["link"] not in stale]
    gate = [c for c in every if c["actions"] or c["name"] in gates.required]
    return gate, [(c["name"], c["bucket"]) for c in every if c not in gate]


def red(s, failed, running=False):
    """Failed checks: re-run them once their runs have finished (not `running`: #380), and
    red after that. One with no Actions run to re-run (a commit status, another app's check)
    is red with no re-run, since none would change it (#383), once no workflow run for the
    commit is `running`: the CI fix then has every Actions log."""
    if s.rerun:
        return Red(failed)
    no_run = any(not run_ids([c]) for c in failed)
    if running:
        s.greens = 0
        going = "a workflow run" if no_run else "its run"
        s.doing = f"{WAITING_FOR_CI} {pr_number(s.url)} ({names(failed)} red, {going} still going)"
        return None
    if no_run:
        return Red(failed)
    s.rerun = True
    s.stale.update({c["link"]: c["name"] for c in failed})
    s.greens = 0
    s.doing = f"re-running CI on PR {pr_number(s.url)}"
    return Rerun(failed)


def not_red(s, v, now, gate, gates, running):
    """No failed check: merge once green on GREEN_POLLS looks in a row (a look with a run
    still `running` is not green); no check at all for no_ci_wait is no CI; green with nothing
    changing for STALL_LIMIT stops; else poll."""
    # a required or re-run check that hasn't shown yet is not green; required gates a merge
    # only: the night PR's (no methods: never merged) may skip drafts and never show (#440)
    required = set(gates.required) if gates.methods is not None else set()
    missing = (required | set(s.stale.values())) - {c["name"] for c in gate}
    green = bool(gate) and not missing and all(c["bucket"] == "pass" for c in gate)
    green = green and not running
    s.counted_green = green
    s.greens = s.greens + 1 if green else 0
    look = (s.sha, v["mergeStateStatus"], sorted(tuple(c.values()) for c in gate))
    if look != s.last:
        s.last, s.since = look, now
    what = "merging PR" if green else WAITING_FOR_CI
    s.doing = f"{what} {pr_number(s.url)}"
    if s.greens >= GREEN_POLLS and s.merges < MERGE_TRIES:
        s.merges += 1
        return MergeNow(s.sha)
    if not gate and not missing and now - s.seen >= gates.no_ci_wait:
        return NoCi(s.sha)
    if green and now - s.since >= STALL_LIMIT:
        return Stop(stalled(s.url, v["mergeStateStatus"], s.refused))
    return None


def after_merge(watch, refused):
    """After a merge call: GitHub's refusal, if any, decides. A head or base that moved under
    it waits for the next look; a PR GitHub calls not mergeable (#196) or behind its base
    (#471) rebases; a rule GitHub enforces stops with its reason (waiting or a rebase won't
    help, #489)."""
    s = watch.copy()
    s.refused = refused or watch.refused
    rebase = rebase_for(refused)
    if rebase:
        return s, rebase
    if refused and not MOVED.search(refused):
        why = f"{s.url} not merged: GitHub refused the merge: {refused}"
        return s, Stop(Reason(StopKind.UNMERGED, why))
    return s, None


def stalled(url, merge_state, refused):
    """A stop for a green PR that didn't merge and didn't change for STALL_LIMIT."""
    return Reason(
        StopKind.UNMERGED,
        f"{url} not merged: checks green, merge state {merge_state}, "
        f"nothing changed for {STALL_LIMIT // 60} min"
        + (f"; GitHub said: {refused}" if refused else ""),
    )


def timed_out(url, held=None):
    """The CI wait's stop once its CI_TIMEOUT is up; `held`: what held its last look back from
    green (runs still going), if anything."""
    why = f"timed out after {CI_TIMEOUT // 60} min waiting for CI on {url}"
    return Stop(Reason(StopKind.SLOW_CI, why + (f" ({held})" if held else "")))
