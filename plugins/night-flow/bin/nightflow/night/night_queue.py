"""The night's queue: starting tickets, a ticket's thread, and the machine slot a ticket gives up
while its PR waits on CI."""

import collections
import contextlib
import re
import threading
import time

from .. import process
from ..core import ISSUE_GONE, ISSUE_POLL, NIGHT, POLL, QUEUE_LIMIT, READY_FIELDS, SOLO, TONIGHT
from ..kinds import StopKind
from ..stops import GitHubError, NetworkError, NightStop, Reason, Stopped, TicketStop, stop_of
from ..text import clip
from .queue_rules import SOLO_WAIT, Candidate, fits, not_ready, plan

# what the queue reads besides its parts: its `agent_runs` (their usage-limit pause, each
# ticket's temp folder), the night's `cap` (tickets at once on the machine) and its `lock`
QueueOf = collections.namedtuple("QueueOf", "agent_runs cap lock")


class Queue:
    """The loop that starts tonight's tickets by queue_rules.py, each on its own thread, and
    keeps the slot and lane each one holds."""

    def __init__(self, say, view, tickets, github, stops, of):
        self.say, self.view, self.tickets, self.github = say, view, tickets, github
        self.stops = stops  # the night's stops: no ticket starts once it has one; Ctrl+C
        self.agent_runs, self.cap, self.lock = of  # a QueueOf
        self.running = {}  # number -> its Candidate's slot: its lane, or SOLO
        self.lanes = {}  # number -> its Candidate's lane: a parked solo ticket still holds it
        self.parked = set()  # tickets whose PR waits on CI: their machine slot is free (#115)
        self.wanting = set()  # parked tickets waiting to take their slot back: they go first
        self.wake = threading.Event()  # a ticket thread ended: the loop need not sleep out its poll
        self.me = None  # the signed-in GitHub user, once asked (login)
        # number -> its job: second tries the queue starts ahead of the others (#463)
        self.jobs = {}
        self.solo_since = {}  # number -> process.clock() a ready solo ticket first waited (#458)
        # spec number -> whether a ticket naming it may start: False when this repo has no such
        # issue, looked at once a night (#507)
        self.specs = {}
        self.spec_lines = {}  # number -> the spec its `## Parent` line names, from the snapshot

    def candidates(self, tickets):
        """The `tickets` (numbers) not yet started tonight, each a Candidate as GitHub has it
        now."""
        branches = process.run("git", "ls-remote", "--heads", "origin", "ticket/*")
        taken = {int(m) for m in re.findall(r"refs/heads/ticket/(\d+)-", branches)}
        taken -= {int(k) for k in self.tickets.night.get("keptWork", {})}  # #448: picked up
        return [
            self.candidate(n, taken)
            for n in tickets
            if str(n) not in self.tickets.data and n not in self.running
        ]

    def candidate(self, n, taken):
        """Ticket `n` as GitHub has it now, `taken` the numbers with a ticket/* branch. One
        GitHub refuses to show (deleted, moved, hidden) is not ready, so the others still start
        (#470); GitHub down (a NetworkError) is the whole read's: read_failed() decides."""
        try:
            issue = self.github.json("issue", "view", str(n), "--json", READY_FIELDS)
        except (NetworkError, NightStop):  # down, or gh signed out: the whole read's
            raise
        except RuntimeError as e:
            return Candidate.unreadable(n, clip(str(e), 120))
        return Candidate.read(issue, taken, self.login(), self.spec_gone(issue))

    def spec_gone(self, issue):
        """The spec `issue`'s spec line (in the snapshot) names when this repo has no such
        issue, else 0: it isn't ready (#507). GitHub's own parent always exists. Each spec is
        looked at once a night; a look GitHub refuses otherwise is remembered as no stop, for
        the ticket's start to decide, and GitHub down (a NetworkError) is the whole read's."""
        spec = None if issue.get("parent") else self.spec_lines.get(str(issue["number"]))
        if not spec:
            return 0
        if spec not in self.specs:
            try:
                self.github.json("issue", "view", str(spec), "--json", "number")
                self.specs[spec] = True
            except GitHubError as e:
                self.specs[spec] = not ISSUE_GONE.search(str(e))
        return 0 if self.specs[spec] else spec

    def add(self, n, job):
        """Start ticket `n`, already in tonight's records, as `job(candidate)` on its own
        thread, ahead of the tickets not started yet and under the same cap and lanes: a
        second try (#463). Its own ticket/* branch is its work, so it never holds it back."""
        self.jobs[n] = job

    def held_over(self):
        """The Candidates of the jobs not started yet (add()), each as GitHub has it now."""
        return [self.candidate(n, ()) for n in self.jobs]

    def login(self):
        """The signed-in GitHub user, asked once."""
        if not self.me:
            self.me = self.github.gh("api", "user", "--jq", ".login")
        return self.me

    def run_queue(self, snap, ticket):
        """Start each ticket of `snap` (the queue as the night started) once it is ready and
        fits, each on its own thread running `ticket(candidate)`, until none runs and none can
        start."""
        self.spec_lines = snap.get("specLines", {})  # a night opened before 0.12.3 has none
        woke = True
        checked = {}  # clock() of the last new-issue check and queue read: both cost GitHub calls
        while True:
            self.wake.clear()  # before reading state, so an end after this point is not missed
            may_start = self.show_pause()
            # idle before the queue read: a ticket that ends during it may free a waiting one
            # (a solo ticket), so the night ends only if nothing ran while the queue was read
            with self.lock:
                idle = not self.running
            started = self.try_start(snap, woke, checked, ticket, idle) if may_start else []
            if idle and not started and not (may_start and self.agent_runs.paused()):
                break
            woke = self.wake.wait(POLL)

    def show_pause(self):
        """Show on the board why no ticket starts now, if one may not. Return whether tickets
        may start (no night stop, GitHub answering); a usage-limit pause still lets the night
        wait for it. While GitHub is down the running tickets go on (#447)."""
        may_start = not self.stops.reasons
        if not may_start:
            self.view.queue({})  # nothing more starts: no ticket is waiting for a slot
        if may_start and self.github.down():
            self.view.doing("GitHub isn't answering: no ticket starts until it does")
            return False
        if may_start and self.agent_runs.paused():
            self.view.doing(
                f"usage limit: no ticket starts before {self.agent_runs.paused_until:%H:%M}"
            )
        else:
            self.view.done()
        return may_start

    def try_start(self, snap, woke, checked, ticket, idle):
        """start_ready() unless a usage limit pauses agents or GitHub is down. A queue read
        that fails is tried again later while a ticket runs (not `idle`), else read_failed()
        decides. A rate limit resetting too late stops the night with a report. Return the
        started numbers."""
        if self.agent_runs.paused() or self.github.down():
            return []
        try:
            return self.start_ready(snap, woke, checked, ticket)
        except NightStop as e:  # GitHub's rate limit resets too late, or gh is signed out
            self.stops.stop_night(stop_of(e))
        except (NetworkError, GitHubError) as e:
            self.read_failed(e, idle)
        return []

    def read_failed(self, e, idle):
        """The queue read failed with `e`: tried again later while a ticket runs (not `idle`).
        With nothing running, GitHub down (a NetworkError) ends the queue once a ticket ran
        tonight, so the night's end takes care of its work (#447); before any did, it cuts the
        night off for `--resume` (#237). GitHub refusing the read stops the night."""
        if not idle:
            self.say.log(f"queue read failed, trying again later: {e}", kind=StopKind.GITHUB)
        elif isinstance(e, NetworkError):
            if not self.tickets.data.keys() - {NIGHT}:
                raise e
            self.say.log(f"queue read failed, the queue ends: {e}", kind=StopKind.GITHUB_DOWN)
        else:
            self.stops.stop_night(Reason(StopKind.GITHUB, f"queue read failed: {e}"))

    def due(self, checked, key):
        """True once every ISSUE_POLL seconds per key, and the first time."""
        t = process.clock()
        if key in checked and t - checked[key] < ISSUE_POLL:
            return False
        checked[key] = t
        return True

    def start_ready(self, snap, woke, checked, ticket):
        """Check for new issues every ISSUE_POLL, then start the ready tickets that fit. The queue
        is read only with a free slot, and then when a ticket just ended (`woke`), nothing runs,
        or every ISSUE_POLL (an owner may unblock one by hand). Return the started numbers."""
        if self.due(checked, "issues"):
            new = self.github.json(
                "issue",
                "list",
                "--state",
                "all",
                "--search",
                f"created:>{snap['started']}",
                "--json",
                "number,title,labels",
                "--limit",
                str(QUEUE_LIMIT),
            )
            # only a new issue with the night's label stops it (#114); a new sub-issue or
            # blocker of a queued ticket keeps that ticket from starting anyway (not_ready)
            ours = [i for i in new if TONIGHT in [x["name"] for x in i.get("labels") or []]]
            others = {str(i["number"]): i.get("title", "") for i in new if i not in ours}
            if others and others != self.tickets.night.get("openedDuringNight"):
                self.tickets.note_night(openedDuringNight=others)
            if ours:
                self.stops.stop_night(
                    Reason(
                        StopKind.NEW_ISSUES,
                        f"new issue(s) with the night's label {TONIGHT}, review them "
                        "first: " + ", ".join(f"#{i['number']}" for i in ours),
                    )
                )
                return []
        with self.lock:
            active, held = self.on_machine()
            # a running solo ticket leaves no free slot, so the queue isn't read for nothing;
            # a ticket back from its CI wait goes before any new one
            free = len(active) < self.cap and SOLO not in active.values() and not self.wanting
            idle = not self.running
        if not free or not (woke or idle or self.due(checked, "queue")):
            return []
        checked["queue"] = process.clock()
        cands = self.held_over() + self.candidates(snap["tickets"])
        # why the others can't start: the report lists a ticket that never did, and why
        waiting = {str(c.number): not_ready(c, {}, TONIGHT) for c in cands}
        self.tickets.note_night(notReady={k: v for k, v in waiting.items() if v})
        drain = self.solo_turns(cands, waiting)
        with self.lock:
            active, held = self.on_machine()
            starts, waits = plan(cands, active, self.cap, TONIGHT, held, drain)
            for c in starts:
                self.running[c.number] = c.slot
                self.lanes[c.number] = c.lane
        self.view.queue(waits)
        for c in starts:
            job = self.jobs.pop(c.number, None)
            if job is None:  # a second try's start was logged with its second try
                self.say.events.started(c.number, c.title, c.tags)
            threading.Thread(target=self.work, args=(c, job or ticket), daemon=True).start()
        return [c.number for c in starts]

    def solo_turns(self, cands, waiting):
        """The ready solo tickets among `cands` (`waiting`: why each can't start, None when
        ready) that waited SOLO_WAIT since a queue read first found them ready: the slots
        drain for them (#458)."""
        now = process.clock()
        ready = [c.number for c in cands if c.slot == SOLO and not waiting[str(c.number)]]
        self.solo_since = {n: self.solo_since.get(n, now) for n in ready}
        return {n for n, t in self.solo_since.items() if now - t >= SOLO_WAIT}

    def on_machine(self):
        """Under the lock: ({number: slot} of the tickets on the machine, the lanes of those
        whose PR waits on CI)."""
        parked = self.parked
        active = {k: v for k, v in self.running.items() if k not in parked}
        return active, {self.lanes.get(k, self.running[k]) for k in parked if k in self.running}

    def settle(self, seconds):
        """Wait up to `seconds` for every ticket thread to end, once the night stops: a ticket
        inside a merge finishes it, and records it, before the end chores run (#484 L11)."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            with self.lock:
                if not self.running:
                    return
            self.wake.wait(0.05)
            self.wake.clear()

    # -- one ticket ----------------------------------------------------------
    def work(self, issue, ticket):
        """Ticket `issue` (a Candidate) on its own thread: `ticket(issue)`, then any ending
        recorded as a stop, and its slot freed."""
        n = issue.number
        with self.view.owner(n):
            try:
                self.agent_runs.open_tmp(n)
                ticket(issue)
            except Stopped:
                pass  # Ctrl+C: stopped_by_you reports it
            except Exception as e:  # any ending is a stop, a surprise too: never silently skipped
                self.stop(n, e)
            finally:
                self.agent_runs.close_tmp(n)
                with self.lock:
                    self.running.pop(n, None)
                    self.parked.discard(n)
                self.wake.set()

    def stop(self, n, e):
        """Ticket `n` ended with `e`. A TicketStop, a network error that outlasted its tries
        (#237) or GitHub's wait, or any gh command GitHub refused (#447), stops this ticket
        only; a NightStop or any other surprise stops the night."""
        reason = stop_of(e, self.stops.stopping())
        if reason is None:
            return
        if isinstance(e, (TicketStop, NetworkError, GitHubError)):
            self.stops.stop_ticket(n, reason)
        elif isinstance(e, NightStop):
            self.stops.stop_night(reason, n)
        else:  # a surprise names its ticket
            self.stops.stop_night(Reason(reason.kind, f"#{n} {reason}"), n)

    @contextlib.contextmanager
    def parked_while(self, n):
        """While a ticket's PR waits on CI its machine slot is free: the next ticket's agents
        run (#115). It stays parked after: only a fix or a rebase takes a slot back (take_slot);
        a merge or a stop is recorded at once, with no wait for the machine (#246)."""
        if not isinstance(n, int):
            yield
            return
        with self.lock:
            self.parked.add(n)
        self.wake.set()  # the queue may start a ticket in the freed slot
        try:
            yield
        except BaseException:  # it ends here: no slot to take back
            with self.lock:
                self.parked.discard(n)
            raise

    def take_slot(self, n):
        """Wait until ticket `n`, parked, fits on the machine again as the queue would start it,
        keeping the solo rule; then it holds its slot. It goes ahead of any ticket not started
        yet. A ticket that isn't parked (the night's review fix) holds its place already."""
        if n not in self.parked:
            return
        with self.lock:
            self.wanting.add(n)
        try:
            while True:
                with self.lock:
                    if fits(n, self.running, self.parked, self.cap):
                        self.parked.discard(n)
                        return
                if self.stops.stopping():
                    raise Stopped
                self.wake.wait(1)
        finally:
            with self.lock:
                self.wanting.discard(n)
