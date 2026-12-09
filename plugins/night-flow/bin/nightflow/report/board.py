"""The live board: built from the night's state, redrawn on a clock."""

import collections
import re
import shutil

from .. import process
from ..agent.agent_launch import running_command
from ..core import HEARTBEAT, NIGHT, VIEW_EVERY
from ..settings import settings_short
from ..text import step_name
from .view import Board as BoardView
from .view import BoardTicket, Doing, board_rows

# what the board reads: the night's `lock`, its tickets' records (`tickets`), its `queue` (the
# tickets in flight), its `agent_runs` (the agents running), its `stops`, and `opener` (the
# queue as the night started, once open)
BoardOf = collections.namedtuple("BoardOf", "lock tickets queue agent_runs stops opener")


class Board:
    """The live board of a night: on a terminal, redrawn every VIEW_EVERY seconds; every
    HEARTBEAT seconds as plain lines, to night.log and, with no live view, to the terminal.
    Given its lines (`say`), its view, its settings (a NightOf) and what it reads (a BoardOf)."""

    def __init__(self, say, view, of, parts):
        self.say, self.view, self.of, self.parts = say, view, of, parts

    def heartbeat(self, done):
        """What each ticket is doing, until `done` is set; then the old screen back."""
        live = self.view.live
        last = process.clock()
        while not done.wait(VIEW_EVERY if live else HEARTBEAT):
            with self.parts.lock:
                agents = self.parts.agent_runs.running()
            lines = self.view.lines(agents)
            if live:
                self.view.draw(self.screen())
            if not live or process.clock() - last >= HEARTBEAT:
                last = process.clock()
                for line in lines:
                    self.say.log(line, terminal=not live)
        self.view.close()

    def board(self):
        """What the live board shows now: a view.Board, from the night's state and the view's."""
        p, of = self.parts, self.of
        with p.lock:
            results = {k: dict(v) for k, v in p.tickets.data.items()}
            running, agents = set(p.queue.running), p.agent_runs.running()
            stops = list(p.stops.reasons)
        now = self.view.now()
        current = dict(now.current)
        for a in sorted(agents, key=lambda a: a.start):
            text = f"{step_name(a.ticket, a.kind)} running"
            current[a.ticket] = Doing(text, a.start, running_command(a))
        now = now._replace(current=current)
        snap = p.opener.snap or {}
        tickets = tuple(
            board_ticket(n, snap, results, running, now) for n in snap.get("tickets", [])
        )
        return BoardView(
            of.repo,
            of.date,
            of.cap,
            of.cfg["model"],
            took=process.clock() - now.since,
            cost=sum(now.costs.values()),
            total=len(tickets),
            tickets=tickets,
            others=tuple((k, current[k]) for k in ("night", "queue") if k in current),
            stops=tuple(stops),
            settings=settings_short(of.cfg, of.sources),
            warnings=now.warnings,
        )

    def screen(self):
        """The live view's rows for this terminal: at most two thirds of its height, so a
        few log lines above stay in sight."""
        size = shutil.get_terminal_size()
        return board_rows(
            self.board(),
            process.clock(),
            self.view.style,
            size.columns - 1,
            max(size.lines * 2 // 3, 5),
        )


def ticket_state(n, status, running, now):
    """Ticket `n`'s state on the board: merged or stopped (its `status` in results.json),
    running, waiting (ready, not started), unfinished (an earlier start of this night lost it)
    or queued. `now` is the view's ViewNow."""
    if status in ("merged", "stopped"):
        return status
    if n in running or n in now.current:
        return "running"
    if n in now.waits:
        return "waiting"
    if status == "running":
        return "unfinished"
    return "queued"


def board_ticket(n, snap, results, running, now):
    """Ticket `n`'s BoardTicket, from the night's `snap`, its `results`, the tickets `running`
    and `now`, the view's ViewNow."""
    r = results.get(str(n), {})
    state = ticket_state(n, r.get("status"), running, now)
    not_ready = results.get(NIGHT, {}).get("notReady", {}).get(str(n))
    return BoardTicket(
        n,
        r.get("title") or snap.get("titles", {}).get(str(n), ""),
        state,
        tags=tuple(now.tags.get(n, ())),
        doing=now.current.get(n),
        done=tuple(now.history.get(n, ())),
        wait=now.waits.get(n),
        reason=r.get("reason"),
        pr=r.get("pr"),
        started=now.started.get(n),
        took=now.took.get(n),
        cost=now.costs.get(n),
        notes=now.notes.get(n, ()),
        why=wont_run(not_ready, results) if state == "queued" else None,
    )


def wont_run(why, results):
    """A queued ticket's reason it can't start (results.json's notReady), as the board says it:
    "won't run tonight: #12 stopped" for a blocker that stopped tonight. None: it may still."""
    if not why:
        return None
    blockers = re.findall(r"#(\d+)", why) if why.startswith("blocked by") else []
    stopped = [f"#{b}" for b in blockers if results.get(b, {}).get("status") == "stopped"]
    if stopped:
        return f"won't run tonight: {', '.join(stopped)} stopped"
    if blockers:
        return why  # a blocker still running or queued: it may run later tonight
    return f"won't run tonight: {why}"
