"""The CI wait: takes a ticket's PR from open to merged, or to the reason it can't be."""

import collections
import dataclasses
import threading

from .core import (
    CI_TIMEOUT,
    GREEN_POLLS,
    MERGE_TRIES,
    METHOD_REFUSED,
    MOVED,
    POLL,
    SLOW_CALL,
    STALL_LIMIT,
    UNMERGEABLE,
)
from .issues import body_hash
from .kinds import StopKind
from .night_log import WAITING_FOR_CI
from .repo_facts import pr_checks, runs_going
from .stops import NetworkError, Reason, Stopped
from .text import clip, names, pr_number, pr_repo, run_ids, who

__all__ = ["CiWait", "Gates", "MergeMethods", "Tell", "WaitPr"]

# -- what it is given ---------------------------------------------------------------
# the PR: its `url`; `issue`, the ticket's number ("night" for the night's fix); `snapshot`, the
# hash of the issue's text as the night started (None: nothing to check before the merge)
WaitPr = collections.namedtuple("WaitPr", "url issue snapshot")

# what a merge goes by: `required`, the checks a ruleset, branch protection or requiredChecks
# name, on top of the Actions checks (#382); `no_ci_wait`, seconds a head commit may show no
# check at all; `methods`, the night's MergeMethods
Gates = collections.namedtuple("Gates", "required no_ci_wait methods")

# where the wait says what happens: `note(text, warn=False, kind=None)`, a log line that shows
# on the board too; `log(text)`, a log line only; `doing(text)`, the board's line for the ticket
# now; `outside(checks)`, the checks outside the gate, for the report
Tell = collections.namedtuple("Tell", "note log doing outside")


# -- what it returns: one of these ---------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Merged:
    """The PR merged."""


@dataclasses.dataclass(frozen=True)
class Conflict:
    """The PR conflicts with the night branch."""


@dataclasses.dataclass(frozen=True)
class Red:
    """The gating checks still failed: after one re-run, or with none to re-run or taken."""

    failed: list  # those checks


@dataclasses.dataclass(frozen=True)
class Stop:
    """The ticket stops, with `reason` (a Reason)."""

    reason: str


# -- what one look decides besides a result (none: look again after a poll) -------------
Rerun = collections.namedtuple("Rerun", "failed")
MergeNow = collections.namedtuple("MergeNow", "sha")
NoCi = collections.namedtuple("NoCi", "sha")


@dataclasses.dataclass
class Watch:
    """What the wait knows between looks at the PR."""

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


class CiWait:
    """Takes a ticket's PR from open to merged, or to the reason it can't be: one look at the
    PR per poll, its failed Actions checks re-run once their runs finish, and the merge once its gating checks are green
    on GREEN_POLLS looks in a row. Given GitHub, a clock (now(), sleep()), a Tell and a
    `stopping()` check (Ctrl+C)."""

    def __init__(self, github, clock, tell, stopping):
        self.github, self.clock, self.tell, self.stopping = github, clock, tell, stopping

    def run(self, pr, gates, own=None, settle=False):
        """Wait for the checks on the head commit of `pr` (a WaitPr) by `gates` (Gates), and
        merge it once they pass. `own`: the head commits night-flow pushed (None: any head);
        another head is a person's, and the PR never merges. `settle`: a poll first (after a
        rebase for a conflict, GitHub may still say dirty). Return Merged, Conflict, Red or
        Stop. Raises Stopped on Ctrl+C."""
        now = self.clock.now()
        watch = Watch(pr.url, own, deadline=now + CI_TIMEOUT, seen=now, since=now)
        if settle:
            self.clock.sleep(POLL)
        while True:
            if self.stopping():  # Ctrl+C or a crash: this ticket is already marked stopped
                raise Stopped
            if self.clock.now() >= watch.deadline:  # no look once the wait is over
                return timed_out(pr.url, watch.held)
            try:  # a closed lid or a drop: look again, until CI_TIMEOUT (#290)
                watch, result = self.look(watch, pr, gates)
            except NetworkError as e:  # the look didn't happen: the watch stays as it was
                self.offline(pr.url, e)
                continue
            if result is not None:
                return result
            outside = ", ".join(f"{c} {b}" for c, b in watch.outside)
            self.tell.doing(watch.doing + (f" (not gating: {outside})" if outside else ""))
            self.clock.sleep(POLL)

    def look(self, watch, pr, gates):
        """One look: what GitHub says, the table's decision, and its re-run or merge. Return
        (the watch after it, a result or None). A NetworkError on any call throws."""
        asked = self.clock.now()
        v = self.github.json(
            "pr", "view", pr.url, "--json", "state,mergeStateStatus,headRefOid,statusCheckRollup"
        )
        now = self.clock.now()
        after, action = decide(watch, v, now, now - asked, gates)
        if isinstance(action, Rerun) and self.failed_run_going(pr.url, after.sha, action.failed):
            after, action = decide(watch, v, now, now - asked, gates, running=True)
        held = after.counted_green and self.still_running(pr.url, after.sha)
        if held:  # the run list is asked only of a green look, or a red one to re-run (above)
            after, action = decide(watch, v, now, now - asked, gates, running=True)
            after.doing += f" ({held})"
            after.held = held
        if after.outside != watch.outside:  # outside checks: in the report
            self.tell.outside([f"{c} ({b})" for c, b in after.outside])
        if isinstance(action, Rerun):
            return after, None if self.rerun(pr.url, action.failed) else Red(action.failed)
        if isinstance(action, MergeNow):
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
        refuses to re-run it until then (#380). A run list that can't be read is no answer,
        so the re-run is tried. A NetworkError throws: the look didn't happen."""
        going, error = self.read_runs(url, sha)
        if error:
            self.tell.log(f"{url}: can't read the workflow runs, re-running ({error})")
            return False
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
        refused = self.merge_call(pr.url, methods, sha)
        if refused:
            # one that calls the PR not mergeable is a conflict, which the rebase that follows
            # logs and handles: no gap of its own (#227)
            kind = None if UNMERGEABLE.search(refused) else StopKind.UNMERGED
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
                error = str(e).split(" failed: ", 1)[-1]
            next_method = methods.refused(method) if METHOD_REFUSED.search(error) else None
            if next_method is None:
                return clip(error)
            if next_method != method:
                self.tell.log(
                    f"GitHub refused {method} merging here: night PRs merge with {next_method}"
                )
            method = next_method


# -- the decision table: one look, no side effect ------------------------------------
def decide(watch, v, now, took, gates, running=False):
    """One look at the PR (`v`, `gh pr view` at `now`, which took `took` seconds), decided
    by `gates`; `running`: a workflow run the look depends on hasn't finished: on a green look
    any run for the head commit, so it is not green; on a red one a failed check's run, so it
    isn't re-run yet. Return (the watch after it, the action): a result, Rerun, MergeNow, NoCi,
    or None to look again."""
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
    gate = gating(s, v, gates)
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
    if v["mergeStateStatus"] == "DIRTY":
        return Conflict()
    if now >= s.deadline:
        return timed_out(url, s.held)
    head = v.get("headRefOid")
    if s.own is not None and head and head not in s.own:
        return Stop(foreign(url, head))
    return None


def gating(s, v, gates):
    """The checks that gate the merge: every Actions check, and the required ones whatever
    app runs them (#382); the others are kept in s.outside."""
    every = [c for c in pr_checks(v.get("statusCheckRollup")) if c["link"] not in s.stale]
    gate = [c for c in every if c["actions"] or c["name"] in gates.required]
    s.outside = [(c["name"], c["bucket"]) for c in every if c not in gate]
    return gate


def red(s, failed, running=False):
    """Failed checks: re-run them once their runs have finished (not `running`: #380), and
    red after that. One with no Actions run to re-run (a commit status, another app's check)
    is red at once: no re-run would change it (#383)."""
    if s.rerun or any(not run_ids([c]) for c in failed):
        return Red(failed)
    if running:
        s.greens = 0
        s.doing = f"{WAITING_FOR_CI} {pr_number(s.url)} ({names(failed)} red, its run still going)"
        return None
    s.rerun = True
    s.stale.update({c["link"]: c["name"] for c in failed})
    s.greens = 0
    s.doing = f"re-running CI on PR {pr_number(s.url)}"
    return Rerun(failed)


def not_red(s, v, now, gate, gates, running):
    """No failed check: merge once green on GREEN_POLLS looks in a row (a look with a run
    still `running` is not green); no check at all for no_ci_wait is no CI; green with nothing
    changing for STALL_LIMIT stops; else poll."""
    # a required or re-run check that hasn't shown yet is not green
    missing = (set(gates.required) | set(s.stale.values())) - {c["name"] for c in gate}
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
    it waits for the next look; a PR GitHub calls not mergeable conflicts, so it rebases
    (#196); any other rule GitHub enforces stops (waiting won't help)."""
    s = watch.copy()
    s.refused = refused or watch.refused
    if refused and UNMERGEABLE.search(refused):
        return s, Conflict()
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


def foreign(url, sha):
    """A stop for a commit on a ticket's branch that night-flow didn't make (#146)."""
    return Reason(
        StopKind.CHANGED_BY_PERSON,
        f"{url} not merged: its branch has commit {sha[:7]}, which night-flow didn't push",
    )


def timed_out(url, held=None):
    """The CI wait's stop once its CI_TIMEOUT is up; `held`: what held its last look back from
    green (runs still going), if anything."""
    why = f"timed out after {CI_TIMEOUT // 60} min waiting for CI on {url}"
    return Stop(Reason(StopKind.SLOW_CI, why + (f" ({held})" if held else "")))


class MergeMethods:
    """The merge methods the repo allows, the first one in use: shared by every ticket, with
    its own lock, so two tickets refused at once drop a method only once."""

    def __init__(self, methods):
        self.methods, self.lock = list(methods), threading.Lock()

    def __getitem__(self, i):
        with self.lock:
            return self.methods[i]

    def __len__(self):
        with self.lock:
            return len(self.methods)

    def __eq__(self, other):
        with self.lock:
            return self.methods == list(other)

    __hash__ = None  # compared by its methods, so never a dict key

    def refused(self, method):
        """GitHub refused `method` here: the method to try now, or None if none is left."""
        with self.lock:
            if self.methods[0] == method:
                if len(self.methods) == 1:
                    return None
                self.methods.pop(0)
            return self.methods[0]
