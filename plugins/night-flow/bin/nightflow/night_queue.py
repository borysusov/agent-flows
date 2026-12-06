"""The night's queue: starting tickets, a ticket's thread, a solo ticket's calm machine, and the machine slot a ticket gives up while its PR waits on CI."""

import contextlib
import json
import os
import re
import threading

from .core import (
    ISSUE_POLL,
    NIGHT,
    POLL,
    QUEUE_LIMIT,
    READY_FIELDS,
    SOLO,
    NightStop,
    Stopped,
    TicketStop,
    clock,
    deadline_at,
    elapsed,
    now,
    pause,
    run,
)
from .kinds import Reason, crash, reason_of
from .queue import fits, lane, not_ready, pick, queue_waits, slot
from .workspace import CALM_POLL, CALM_SAMPLE, busy, machine_reading, throttled


class QueueMixin:
    """The night's queue: starting tickets, a ticket's thread, a solo ticket's calm machine, and the machine slot a ticket gives up while its PR waits on CI."""

    def candidates(self, tickets):
        branches = run("git", "ls-remote", "--heads", "origin", "ticket/*")
        taken = {int(m) for m in re.findall(r"refs/heads/ticket/(\d+)-", branches)}
        out = []
        for n in tickets:
            if str(n) in self.results or n in self.running:
                continue
            i = self.github.json(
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
        if not getattr(self, "me", None):
            self.me = self.github.gh("api", "user", "--jq", ".login")
        return self.me

    def run_queue(self):
        self.preflight()
        snap = self.open_night()
        self.protection()
        self.baseline()
        self.clear_tmp()
        self.retry_cut_off()
        # the pid tells a later report whether a ticket still `running` lost its night
        self.record(NIGHT, testWriter=self.cfg["testWriter"], pid=os.getpid(), repo=self.repo)
        self.log(
            f"queue: {snap['tickets']}, cap {self.cfg['cap']}, model {self.cfg['model']}"
            + (f", models {json.dumps(self.cfg['models'])}" if self.cfg["models"] else ""),
            not self.view.live,
        )
        if self.cfg["deadline"]:
            self.deadline = deadline_at(self.cfg["deadline"], now())
            self.log(f"deadline {self.deadline:%Y-%m-%d %H:%M}: no new ticket starts after it")
        late, woke = False, True
        checked = {}  # clock() of the last new-issue check and queue read: both cost GitHub calls
        while True:
            self.wake.clear()  # before reading state, so an end after this point is not missed
            if self.deadline and not late and not self.stops and now() >= self.deadline:
                late = True
                self.record(NIGHT, deadlinePassed=self.cfg["deadline"])
                self.log(
                    f"deadline {self.cfg['deadline']} passed: no new tickets, running ones finish"
                )
            started, may_start = [], not self.stops and not late
            if not may_start:
                self.view.queue({})  # nothing more starts: no ticket is waiting for a slot
            if may_start and self.paused():
                self.view.step(f"usage limit: no ticket starts before {self.paused_until:%H:%M}")
            else:
                self.view.done()
            # idle before the queue read: a ticket that ends during it may free a waiting one
            # (a solo ticket), so the night ends only if nothing ran while the queue was read
            with self.lock:
                idle = not self.running
            if may_start and not self.paused():
                try:
                    started = self.start_ready(snap, woke, checked)
                except NightStop as e:  # GitHub's rate limit resets too late
                    self.stop_night(reason_of(e))
            if idle and not started and not (may_start and self.paused()):
                break
            woke = self.wake.wait(POLL)
        return self.finish()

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
            ours = [
                i for i in new if self.cfg["label"] in [x["name"] for x in i.get("labels") or []]
            ]
            others = {str(i["number"]): i.get("title", "") for i in new if i not in ours}
            if others and others != self.tickets.night.get("openedDuringNight"):
                self.record(NIGHT, openedDuringNight=others)
            if ours:
                self.stop_night(
                    Reason(
                        "new-issues",
                        f"new issue(s) with the night's label {self.cfg['label']}, review them "
                        "first: " + ", ".join(f"#{i['number']}" for i in ours),
                    )
                )
                return []
        with self.lock:
            active, held = self.on_machine()
            # a running solo ticket leaves no free slot, so the queue isn't read for nothing;
            # a ticket back from its CI wait goes before any new one
            free = (
                len(active) < self.cfg["cap"]
                and SOLO not in active.values()
                and not getattr(self, "wanting", None)
            )
            idle = not self.running
        if not free or not (woke or idle or self.due(checked, "queue")):
            return []
        checked["queue"] = clock()
        cands = self.candidates(snap["tickets"])
        # why the others can't start: the report lists a ticket that never did, and why
        waiting = {str(c["number"]): not_ready(c, {}, self.cfg["label"]) for c in cands}
        self.record(NIGHT, notReady={k: v for k, v in waiting.items() if v})
        with self.lock:
            active, held = self.on_machine()
            started = pick(cands, active, self.cfg["cap"], self.cfg["label"], held)
            waits = queue_waits(cands, active, started, self.cfg["label"], held)
            for c in cands:
                if c["number"] in started:
                    self.running[c["number"]] = slot(c)
                    self.lanes[c["number"]] = lane(c)
        self.view.queue(waits)
        for c in cands:
            if c["number"] in started:
                solo = ", solo" if slot(c) == SOLO else ""
                self.log(f"start #{c['number']} {c['title']} [{lane(c)}{solo}]")
                threading.Thread(target=self.work, args=(c,), daemon=True).start()
        return started

    def on_machine(self):
        """Under the lock: ({number: slot} of the tickets on the machine, the lanes of those
        whose PR waits on CI)."""
        parked = getattr(self, "parked", set())
        if not hasattr(self, "lanes"):
            self.lanes = {}
        active = {k: v for k, v in self.running.items() if k not in parked}
        return active, {self.lanes.get(k, self.running[k]) for k in parked if k in self.running}

    # -- a calm machine for a solo ticket's timing (#102) -----------------------
    def wait_calm(self, n):
        """Before a solo ticket starts: wait, up to calmWaitMinutes, until the machine is calm
        (low load, no throttling). Still busy at the limit: start anyway, marked."""
        limit, start = self.cfg["calmWaitMinutes"] * 60, clock()
        while True:
            reading = machine_reading()
            why = busy(reading)
            waited = round(clock() - start)
            if not why:
                if waited:
                    self.note(f"#{n} the machine is calm after {elapsed(waited)}: starting")
                break
            if waited >= limit:
                self.note(
                    f"#{n} WARNING: still busy after {elapsed(waited)} ({why}): starting "
                    "anyway, its timing measured while busy",
                    warn=True,
                )
                self.record(n, calm={"waited": waited, "busy": why, "worst": reading})
                return
            if not waited:
                self.note(f"#{n} waiting for a calm machine before a solo ticket: {why}", warn=True)
            self.view.step(f"waiting for a calm machine: {why}")
            if self.stopping:
                raise Stopped
            pause(CALM_POLL)
        self.record(n, calm={"waited": waited, "busy": None, "worst": reading})

    def sample_calm(self, n, stop):
        """While a solo ticket runs: a reading every CALM_SAMPLE seconds; the worst load and the
        first throttling seen go to its result."""
        while not stop.wait(CALM_SAMPLE):
            self.calm_reading(n, machine_reading())

    def calm_reading(self, n, reading):
        with self.lock:
            calm = dict(self.results.get(str(n), {}).get("calm") or {})
        worst = calm.get("worst") or reading
        if reading["load"] >= worst["load"]:
            calm["worst"] = reading
        why = throttled(reading)
        if why and not calm.get("throttled"):
            calm["throttled"] = why
            self.note(
                f"#{n} WARNING: the machine is throttled while a solo ticket runs: {why}", warn=True
            )
        self.record(n, calm=calm)

    # -- one ticket ----------------------------------------------------------
    def work(self, issue):
        n = issue["number"]
        sampling = threading.Event()  # set: a solo ticket's sampler stops
        with self.view.owner(n):
            try:
                self.open_tmp(n)
                if SOLO in issue["labels"] and self.cfg["calmCheck"]:
                    self.wait_calm(n)
                    threading.Thread(
                        target=self.sample_calm, args=(n, sampling), daemon=True
                    ).start()
                self.build_ticket(issue)
            except Stopped:
                pass  # Ctrl+C: stopped_by_you reports it
            except TicketStop as e:  # e.g. an agent run hit maxBudgetUsd
                if not self.stopping:
                    self.skip(n, reason_of(e))
            except NightStop as e:  # a plain reason, e.g. a limit that resets after the deadline
                if not self.stopping:
                    self.stop_night(reason_of(e), n)
            except Exception as e:  # any surprise stops the night, never silently skips
                if not self.stopping:  # after Ctrl+C an error is its echo, not the ticket's
                    self.stop_night(crash(f"#{n} error: {e}"), n)
            finally:
                sampling.set()
                self.close_tmp(n)
                with self.lock:
                    self.running.pop(n, None)
                self.wake.set()

    @contextlib.contextmanager
    def parked_while(self, n):
        """While a ticket's PR waits on CI its machine slot is free: the next ticket's agents
        run (#115). Back, it takes a slot again as the queue would, keeping the solo rule, before
        its fix or rebase runs; it goes ahead of any ticket not started yet."""
        if not isinstance(n, int) or not hasattr(self, "parked"):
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
        self.take_slot(n)

    def take_slot(self, n):
        """Wait until ticket `n`, parked, fits on the machine again; then it holds its slot."""
        with self.lock:
            self.wanting = getattr(self, "wanting", set()) | {n}
        try:
            while True:
                with self.lock:
                    if fits(n, self.running, self.parked, self.cfg["cap"]):
                        self.parked.discard(n)
                        return
                if self.stopping:
                    raise Stopped
                self.wake.wait(1)
        finally:
            with self.lock:
                self.wanting.discard(n)
