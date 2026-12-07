"""The night's queue: starting tickets, a ticket's thread, and the machine slot a ticket gives up while its PR waits on CI."""

import contextlib
import os
import re
import threading

from .core import ISSUE_POLL, NIGHT, POLL, QUEUE_LIMIT, READY_FIELDS, SOLO, TONIGHT
from .errors import NetworkError, NightStop, Stopped, TicketStop
from .kinds import Reason, crash, reason_of
from .preflight import ALREADY_FAILING, known_failures
from .process import clock, run
from .queue import fits, lane, not_ready, pick, queue_waits, slot


class Queue:
    """The night's queue: starting tickets, a ticket's thread, and the machine slot a ticket gives up while its PR waits on CI."""

    def __init__(self, night):
        self.night = night  # its snapshot, records, stops and the parts a ticket runs on
        self.running = {}  # number -> slot(): its lane, or SOLO
        self.lanes = {}  # number -> lane(): a parked solo ticket still holds its lane
        self.parked = set()  # tickets whose PR waits on CI: their machine slot is free (#115)
        self.wanting = set()  # parked tickets waiting to take their slot back: they go first
        self.wake = threading.Event()  # a ticket thread ended: the loop need not sleep out its poll
        self.me = None  # the signed-in GitHub user, once asked (login)

    def candidates(self, tickets):
        branches = run("git", "ls-remote", "--heads", "origin", "ticket/*")
        taken = {int(m) for m in re.findall(r"refs/heads/ticket/(\d+)-", branches)}
        out = []
        for n in tickets:
            if str(n) in self.night.results or n in self.running:
                continue
            i = self.night.github.json(
                "issue",
                "view",
                str(n),
                "--json",
                READY_FIELDS,
            )
            i["labels"] = [x["name"] for x in i["labels"]]
            i["blockedBy"] = (i["blockedBy"] or {}).get("nodes", [])  # gh returns {nodes: [...]}
            i["has_branch"] = n in taken
            if i["assignees"]:  # the signed-in user's own assignment doesn't hold it back (#182)
                i["assignees"] = [a for a in i["assignees"] if a.get("login") != self.login()]
            out.append(i)
        return out

    def login(self):
        """The signed-in GitHub user, asked once."""
        if not self.me:
            self.me = self.night.github.gh("api", "user", "--jq", ".login")
        return self.me

    def run_queue(self):
        self.night.preflight()
        snap = self.night.open_night()
        self.night.protection()
        self.night.runner.clear_tmp()
        self.night.end.retry_cut_off()
        self.record_known_failures()
        # the pid tells a later report whether a ticket still `running` lost its night
        self.night.record(NIGHT, pid=os.getpid(), repo=self.night.repo)
        self.night.log(
            f"queue: {snap['tickets']}, cap {self.night.cap}, model {self.night.cfg['model']}",
            not self.night.view.live,
        )
        woke = True
        checked = {}  # clock() of the last new-issue check and queue read: both cost GitHub calls
        while True:
            self.wake.clear()  # before reading state, so an end after this point is not missed
            started, may_start = [], not self.night.stops
            if not may_start:
                self.night.view.queue({})  # nothing more starts: no ticket is waiting for a slot
            if may_start and self.night.runner.paused():
                self.night.view.doing(
                    f"usage limit: no ticket starts before {self.night.runner.paused_until:%H:%M}"
                )
            else:
                self.night.view.done()
            # idle before the queue read: a ticket that ends during it may free a waiting one
            # (a solo ticket), so the night ends only if nothing ran while the queue was read
            with self.night.lock:
                idle = not self.running
            if may_start and not self.night.runner.paused():
                try:
                    started = self.start_ready(snap, woke, checked)
                except NightStop as e:  # GitHub's rate limit resets too late
                    self.night.stop_night(reason_of(e))
                except NetworkError as e:  # #237: with nothing running the night is cut off
                    if idle:
                        raise
                    self.night.log(f"queue read failed, trying again later: {e}", kind="github")
            if idle and not started and not (may_start and self.night.runner.paused()):
                break
            woke = self.wake.wait(POLL)
        return self.night.finish()

    def record_known_failures(self):
        """What already fails on the default branch, from its last CI run (no tests run
        here, #262), into the night's folder: each agent's prompt and worktree get it (#254).
        GitHub not answering lists nothing."""
        path = self.night.state / ALREADY_FAILING
        try:
            text = known_failures(self.night.default, self.night.github)
        except RuntimeError as e:
            self.night.log(
                f"the last CI run on {self.night.default} is unknown: {e}", kind="github"
            )
            text = ""
        if text:
            path.write_text(text)
            self.night.log(text.strip(), not self.night.view.live)
        elif path.exists():
            path.unlink()

    def due(self, checked, key):
        """True once every ISSUE_POLL seconds per key, and the first time."""
        t = clock()
        if key in checked and t - checked[key] < ISSUE_POLL:
            return False
        checked[key] = t
        return True

    def start_ready(self, snap, woke, checked):
        """Check for new issues every ISSUE_POLL, then start the ready tickets that fit. The queue
        is read only with a free slot, and then when a ticket just ended (`woke`), nothing runs,
        or every ISSUE_POLL (an owner may unblock one by hand). Return the started numbers."""
        if self.due(checked, "issues"):
            new = self.night.github.json(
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
            if others and others != self.night.tickets.night.get("openedDuringNight"):
                self.night.record(NIGHT, openedDuringNight=others)
            if ours:
                self.night.stop_night(
                    Reason(
                        "new-issues",
                        f"new issue(s) with the night's label {TONIGHT}, review them "
                        "first: " + ", ".join(f"#{i['number']}" for i in ours),
                    )
                )
                return []
        with self.night.lock:
            active, held = self.on_machine()
            # a running solo ticket leaves no free slot, so the queue isn't read for nothing;
            # a ticket back from its CI wait goes before any new one
            free = len(active) < self.night.cap and SOLO not in active.values() and not self.wanting
            idle = not self.running
        if not free or not (woke or idle or self.due(checked, "queue")):
            return []
        checked["queue"] = clock()
        cands = self.candidates(snap["tickets"])
        # why the others can't start: the report lists a ticket that never did, and why
        waiting = {str(c["number"]): not_ready(c, {}, TONIGHT) for c in cands}
        self.night.record(NIGHT, notReady={k: v for k, v in waiting.items() if v})
        with self.night.lock:
            active, held = self.on_machine()
            started = pick(cands, active, self.night.cap, TONIGHT, held)
            waits = queue_waits(cands, active, started, TONIGHT, held)
            for c in cands:
                if c["number"] in started:
                    self.running[c["number"]] = slot(c)
                    self.lanes[c["number"]] = lane(c)
        self.night.view.queue(waits)
        for c in cands:
            if c["number"] in started:
                solo = ", solo" if slot(c) == SOLO else ""
                self.night.log(f"start #{c['number']} {c['title']} [{lane(c)}{solo}]")
                threading.Thread(target=self.work, args=(c,), daemon=True).start()
        return started

    def on_machine(self):
        """Under the lock: ({number: slot} of the tickets on the machine, the lanes of those
        whose PR waits on CI)."""
        parked = self.parked
        active = {k: v for k, v in self.running.items() if k not in parked}
        return active, {self.lanes.get(k, self.running[k]) for k in parked if k in self.running}

    # -- one ticket ----------------------------------------------------------
    def work(self, issue):
        n = issue["number"]
        with self.night.view.owner(n):
            try:
                self.night.runner.open_tmp(n)
                self.night.builder.build_ticket(issue)
            except Stopped:
                pass  # Ctrl+C: stopped_by_you reports it
            except TicketStop as e:  # e.g. an agent run hit maxBudgetUsd
                if not self.night.stopping:
                    self.night.skip(n, reason_of(e))
            except NightStop as e:  # a plain reason, e.g. a limit that resets too late
                if not self.night.stopping:
                    self.night.stop_night(reason_of(e), n)
            except NetworkError as e:  # it outlasted its tries: this ticket only (#237)
                if not self.night.stopping:
                    self.night.skip(n, Reason("github", f"network error: {e}"))
            except Exception as e:  # any surprise stops the night, never silently skips
                if not self.night.stopping:  # after Ctrl+C an error is its echo, not the ticket's
                    self.night.stop_night(crash(f"#{n} error: {e}"), n)
            finally:
                self.night.runner.close_tmp(n)
                with self.night.lock:
                    self.running.pop(n, None)
                    self.parked.discard(n)
                self.wake.set()

    @contextlib.contextmanager
    def parked_while(self, n):
        """While a ticket's PR waits on CI its machine slot is free: the next ticket's agents
        run (#115). It stays parked after: only a fix or a rebase takes a slot back (take_slot);
        a merge or a stop is recorded at once, with no wait for the machine (#246)."""
        if not isinstance(n, int):
            yield
            return
        with self.night.lock:
            self.parked.add(n)
        self.wake.set()  # the queue may start a ticket in the freed slot
        try:
            yield
        except BaseException:  # it ends here: no slot to take back
            with self.night.lock:
                self.parked.discard(n)
            raise

    def take_slot(self, n):
        """Wait until ticket `n`, parked, fits on the machine again as the queue would start it,
        keeping the solo rule; then it holds its slot. It goes ahead of any ticket not started
        yet. A ticket that isn't parked (the night's review fix) holds its place already."""
        if n not in self.parked:
            return
        with self.night.lock:
            self.wanting.add(n)
        try:
            while True:
                with self.night.lock:
                    if fits(n, self.running, self.parked, self.night.cap):
                        self.parked.discard(n)
                        return
                if self.night.stopping:
                    raise Stopped
                self.wake.wait(1)
        finally:
            with self.night.lock:
                self.wanting.discard(n)
