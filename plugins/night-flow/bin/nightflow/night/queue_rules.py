"""The queue's rules: which tickets start now, and why the others wait. Lanes, the solo rule, the
cap; night_queue.py runs the loop that follows them."""

import collections
import dataclasses

from ..core import SOLO
from ..github.issues import missing_spec

# seconds a ready solo ticket lets later tickets start ahead of it; then the slots drain for
# it: no new ticket starts until it has (#458)
SOLO_WAIT = 600

__all__ = [
    "SOLO_WAIT",
    "Candidate",
    "Plan",
    "fits",
    "lane_label",
    "not_ready",
    "own_lane",
    "plan",
    "ready",
]


def lane_label(labels):
    """The ticket's lane:* label among its `labels`, or "" with none."""
    return next((x for x in labels if x.startswith("lane:")), "")


def own_lane(n):
    """The lane of ticket `n` when it has no lane:* label: one of its own, shown with no tag."""
    return f"#{n}"


@dataclasses.dataclass(frozen=True)
class Candidate:
    """A ticket of tonight's queue as one queue read finds it on GitHub (read()): whether it can
    start, and the lane and slot it would hold."""

    number: int
    title: str
    state: str = "OPEN"
    labels: tuple = ()
    assignees: tuple = ()  # logins assigned to it, the signed-in user's own left out (#182)
    blockers: tuple = ()  # numbers of the issues still open that block it
    has_branch: bool = False  # a ticket/<number>-* branch exists from an earlier run
    sub_issues: int = 0
    unread: str = ""  # why GitHub couldn't show it on this read (#470): it waits
    spec_gone: int = 0  # the spec its spec line names, which this repo doesn't have (#507)

    @classmethod
    def unreadable(cls, n, why):
        """Ticket `n`, which this read couldn't show for `why` (an error's text): not ready."""
        return cls(number=n, title="", unread=why or "no answer")

    @classmethod
    def read(cls, issue, branches, me, spec_gone=0):
        """The candidate of `issue`, as `gh issue view --json READY_FIELDS` gives it: `branches`
        are the numbers with a ticket/* branch on origin, `me` the signed-in user's login,
        `spec_gone` the spec its spec line names when this repo has no such issue."""
        blocked = (issue.get("blockedBy") or {}).get("nodes", [])  # gh returns {nodes: [...]}
        return cls(
            number=issue["number"],
            title=issue["title"],
            state=issue["state"],
            labels=tuple(x["name"] for x in issue["labels"]),
            assignees=tuple(a["login"] for a in issue["assignees"] if a.get("login") != me),
            blockers=tuple(b["number"] for b in blocked if b["state"] != "CLOSED"),
            has_branch=issue["number"] in branches,
            sub_issues=(issue.get("subIssuesSummary") or {}).get("total", 0),
            spec_gone=spec_gone,
        )

    @property
    def lane(self):
        """Its lane:* label; a ticket with none is in a lane of its own."""
        return lane_label(self.labels) or own_lane(self.number)

    @property
    def slot(self):
        """What it holds once running: SOLO (the whole machine) or its lane."""
        return SOLO if SOLO in self.labels else self.lane

    @property
    def tags(self):
        """Its lane and solo as the board and night.log show them: "lane:ui, solo", or ""."""
        solo = "solo" if SOLO in self.labels else ""
        return ", ".join(x for x in (lane_label(self.labels), solo) if x)

    def is_spec(self):
        """A spec is the parent of tickets, never a ticket itself."""
        return "spec" in self.labels or self.sub_issues > 0


def not_ready(c, running, label):
    """Why candidate `c` can't start even with its lane and a slot free, or None."""
    if c.number in running:
        return "running"
    if c.unread:
        return f"can't be read: {c.unread}"
    if c.state != "OPEN":
        return "closed"
    if label not in c.labels:
        return f"no longer labelled {label}"
    if c.is_spec():
        return "a spec (the spec label or sub-issues), not a ticket"
    if c.spec_gone:
        return missing_spec(c.spec_gone)
    if c.assignees:  # someone else's
        return f"assigned to {', '.join(c.assignees)}"
    if c.has_branch:
        return f"a ticket/{c.number}-* branch exists from an earlier run"
    if c.blockers:
        return f"blocked by {', '.join(f'#{b}' for b in c.blockers)}"
    return None


def ready(c, running, label):
    """A candidate that starts as soon as its lane and a slot are free."""
    return not_ready(c, running, label) is None


def fits(n, running, parked, cap):
    """Ticket `n`, back from waiting on CI, may run agents again: as plan() would start it now.
    `running`: {number: slot} of every ticket; `parked`: those whose PR waits on CI."""
    active = {k: v for k, v in running.items() if k not in parked and k != n}
    if len(active) >= cap:
        return False
    if running.get(n) == SOLO:
        return not active
    return SOLO not in active.values()


# a queue read's outcome: the candidates that start now (`starts`, in queue order) and what each
# other ready one waits for (`waits`: {number: text})
Plan = collections.namedtuple("Plan", "starts waits")


def plan(candidates, running, cap, label, held=(), drain=()):
    """Who starts now of `candidates` (Candidates in queue order), and why each other ready one
    waits. `running`: {number: slot} of the tickets on the machine; `held`: the lanes of tickets
    whose PR waits on CI (their slot is free, their lane isn't); `drain`: the solo tickets that
    waited SOLO_WAIT. A solo ticket starts only when nothing runs, and nothing starts beside it;
    the others go ahead of it meanwhile, until it has waited SOLO_WAIT: then no new ticket
    starts until it has (#458)."""
    waiting = [c for c in candidates if ready(c, running, label)]
    first = next((c for c in waiting if c.slot == SOLO and c.number in drain), None)
    turn = [first] if first else waiting  # a solo ticket whose turn came: the slots drain
    starts = [] if SOLO in running.values() else first_fits(turn, running, cap, held)
    busy = set(running.values()) | set(held) | {c.slot for c in starts}
    waits = {c.number: wait_for(c, busy, first) for c in waiting if c not in starts}
    return Plan(starts, waits)


def first_fits(waiting, running, cap, held):
    """The ready candidates `waiting` that start now, in queue order, beside no running solo
    ticket: each in a free lane while a slot is free, a solo one only alone."""
    busy, starts = set(running.values()) | set(held), []
    for c in waiting:
        if len(running) + len(starts) >= cap:
            break
        if c.lane in held:
            continue
        if c.slot == SOLO:
            if running or starts:
                continue
            return [c]
        if c.lane in busy:
            continue
        busy.add(c.lane)
        starts.append(c)
    return starts


def wait_for(c, busy, first=None):
    """What ready candidate `c`, left out, waits for, with the lanes and slots `busy` taken and
    `first` the solo ticket whose turn came, if any."""
    if SOLO in busy:
        return "waiting for the solo ticket to end"
    if first is c:
        return "waiting to run alone: no new ticket starts until it does"
    if first:
        return f"waiting for solo #{first.number} to run first"
    if c.slot == SOLO:
        return f"waiting to run alone; later tickets go first for up to {SOLO_WAIT // 60} min"
    if c.lane in busy:
        return f"waiting for a lane ({c.lane})"
    return "waiting for a free slot"
