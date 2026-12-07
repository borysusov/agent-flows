"""Shipping a ticket's branch: the CI wait as a decision table, the fix budget, the merge methods."""

import collections
import threading

from .core import (
    CI_TIMEOUT,
    GREEN_POLLS,
    MERGE_TRIES,
    MOVED,
    NO_CI_WAIT,
    SLOW_CALL,
    STALL_LIMIT,
    UNMERGEABLE,
)
from .github import pr_checks
from .kinds import Reason
from .text import pr_number


def wait_start(now):
    """A wait's state before its first look at the PR (see wait_step)."""
    return {
        "sha": None,  # the head commit the rest is about
        "rerun": False,  # its failed checks were re-run once
        "stale": {},  # re-run check links -> names: their old results don't count
        "greens": 0,  # polls in a row it was green
        "merges": 0,  # merge calls on this head commit
        "refused": None,  # GitHub's last reason for refusing a merge
        "last": None,  # what the PR looked like, to see a stall
        "since": now,  # when it last changed
        "seen": now,  # when this head commit was first seen
        "deadline": now + CI_TIMEOUT,  # the CI timeout, per wait
        "outside": [],  # outside checks (not Actions): shown, never waited for (#117)
        "doing": "",  # what the board shows
    }


def wait_step(state, v, now, took, pr, required=(), only=None, no_ci_wait=NO_CI_WAIT, own=None):  # noqa: C901, PLR0912, PLR0913
    """One look at the PR (`v`, `gh pr view` at `now`, which took `took` seconds), decided with
    no side effect. Return (state, action), action one of ("done", result, detail), ("rerun",
    failed checks), ("merge", sha) or ("poll",). Results as Shipper.wait returns them. `own`: the
    head commits night-flow pushed; any other head is a person's, and the PR never merges."""
    s = dict(state, stale=dict(state["stale"]))
    if took > SLOW_CALL:  # a rate-limit wait: the PR wasn't watched meanwhile
        s["last"] = None
    if v["state"] == "MERGED":
        return s, ("done", "merged", None)
    if v["state"] == "CLOSED":
        return s, ("done", "stop", Reason("closed", f"{pr} was closed without merging"))
    if v["mergeStateStatus"] == "DIRTY":
        return s, ("done", "conflict", None)
    if now >= s["deadline"]:
        return s, timed_out(pr)
    head = v.get("headRefOid")
    if own is not None and head and head not in own:
        return s, ("done", "stop", foreign(pr, head))
    if v.get("headRefOid") != s["sha"]:  # a new head commit: its checks start from nothing
        s.update(sha=v.get("headRefOid"), seen=now, greens=0, merges=0, rerun=False, refused=None)
    every = [c for c in pr_checks(v.get("statusCheckRollup"), only) if c["link"] not in s["stale"]]
    # by default only Actions checks (and required ones) gate; explicit names gate whatever they are
    gate = [c for c in every if only is not None or c["actions"] or c["name"] in required]
    s["outside"] = [(c["name"], c["bucket"]) for c in every if c not in gate]
    failed = [c for c in gate if c["bucket"] in ("fail", "cancel")]
    if failed:
        if s["rerun"]:
            return s, ("done", "red", failed)
        s["rerun"] = True
        s["stale"].update({c["link"]: c["name"] for c in failed})
        s["greens"] = 0
        s["doing"] = f"re-running CI on PR {pr_number(pr)}"
        return s, ("rerun", failed)
    # a required or re-run check that hasn't shown yet is not green
    missing = (set(required) | set(s["stale"].values())) - {c["name"] for c in gate}
    green = bool(gate) and not missing and all(c["bucket"] == "pass" for c in gate)
    s["greens"] = s["greens"] + 1 if green else 0
    look = (s["sha"], v["mergeStateStatus"], sorted(tuple(c.values()) for c in gate))
    if look != s["last"]:
        s["last"], s["since"] = look, now
    s["doing"] = f"merging PR {pr_number(pr)}" if green else f"waiting for CI on PR {pr_number(pr)}"
    if s["greens"] >= GREEN_POLLS and s["merges"] < MERGE_TRIES:
        s["merges"] += 1
        return s, ("merge", s["sha"])
    if not gate and not missing and now - s["seen"] >= no_ci_wait:
        return s, ("done", "no-ci", s["sha"])
    if green and now - s["since"] >= STALL_LIMIT:
        refused = s["refused"]
        return s, (
            "done",
            "stop",
            Reason(
                "unmerged",
                f"{pr} not merged: checks green, merge state {v['mergeStateStatus']}, "
                f"nothing changed for {STALL_LIMIT // 60} min"
                + (f"; GitHub said: {refused}" if refused else ""),
            ),
        )
    return s, ("poll",)


GITHUB_COMMITTER = "noreply@github.com"  # the committer of every merge GitHub makes


def foreign(pr, sha):
    """A stop for a commit on a ticket's branch that night-flow didn't make (#146)."""
    return Reason(
        "changed-by-person",
        f"{pr} not merged: its branch has commit {sha[:7]}, which night-flow didn't push",
    )


def timed_out(pr):
    """The CI wait's action once its CI_TIMEOUT is up."""
    return (
        "done",
        "stop",
        Reason("slow-ci", f"timed out after {CI_TIMEOUT // 60} min waiting for CI on {pr}"),
    )


def merge_result(state, refused, pr):
    """After a merge call: GitHub's refusal, if any, decides. A head or base that moved under
    it waits for the next look; a PR GitHub calls not mergeable conflicts, so it rebases
    (#196); any other rule GitHub enforces stops (waiting won't help)."""
    s = dict(state, refused=refused or state["refused"])
    if refused and UNMERGEABLE.search(refused):
        return s, ("done", "conflict", None)
    if refused and not MOVED.search(refused):
        return s, (
            "done",
            "stop",
            Reason("unmerged", f"{pr} not merged: GitHub refused the merge: {refused}"),
        )
    return s, ("poll",)


class FixBudget:
    """One ticket's fix tries: `per` for each problem (ci, review, rebase: maxFixTries), and
    `total` fix-agent runs in all (twice maxFixTries). A clean rebase for a conflict counts against
    the rebase tries, not the total: no agent ran."""

    def __init__(self, per, total):
        self.per, self.total = per, total
        self.used = collections.Counter()
        self.agents = 0

    def take(self, problem, agent=True):
        """Use one try for `problem`. Return None, or why not: the limit it hit, for a reason."""
        if self.used[problem] >= self.per:
            return f"after {self.per} {'tries' if problem == 'rebase' else 'fix tries'}"
        if agent and self.agents >= self.total:
            return f"after the ticket's {self.total} fix runs (twice maxFixTries)"
        self.used[problem] += 1
        self.agents += agent
        return None

    def attempt(self, problem):
        """The try just taken, for the board: "1/2"."""
        return f"{self.used[problem]}/{self.per}"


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
