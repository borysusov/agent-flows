"""The live board: what each ticket is doing now, drawn on the terminal and written to night.log."""

import collections
import shutil

from . import process
from .core import HEARTBEAT, VIEW_EVERY
from .settings import settings_short
from .view import board_rows

# what the board reads: the night's `lock`, its ticket records (`tickets`), its `queue` (the
# tickets in flight), the agent `runner` (the agents running), its `stops`, and `opener` (the
# queue as the night started, once open)
BoardOf = collections.namedtuple("BoardOf", "lock tickets queue runner stops opener")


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
                agents = list(self.parts.runner.launch.agents.values())
            lines = self.view.lines(agents)
            if live:
                self.view.draw(self.screen())
            if not live or process.clock() - last >= HEARTBEAT:
                last = process.clock()
                for line in lines:
                    self.say.log(line, terminal=not live)
        self.view.close()

    def board(self):
        """What the live view shows now."""
        p, of = self.parts, self.of
        with p.lock:
            results = {k: dict(v) for k, v in p.tickets.data.items()}
            running, agents = set(p.queue.running), list(p.runner.launch.agents.values())
            stops = list(p.stops.reasons)
        settings = settings_short(of.cfg, of.sources)
        head = (of.repo, of.date, of.cap, of.cfg["model"], settings)
        return self.view.board(head, p.opener.snap, results, running, agents, stops)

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
