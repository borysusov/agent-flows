"""A night, start to end: built from its parts, it runs its flow and ends cleanly on Ctrl+C, a lost network or a crash."""

import collections
import contextlib
import signal
import sys
import threading
import traceback
from pathlib import Path

from . import nights
from .agent_launch import mark_of
from .agent_processes import stop_agent
from .agent_run import AgentRuns, AgentRunsOf
from .board import Board, BoardOf
from .cleanup import Cleanup
from .core import CAP, NightOf
from .end_report import EndReport
from .flow import Flow, FlowParts
from .github import GitHub
from .kinds import StopKind
from .night_folder import NightFolder
from .night_log import append_raw
from .night_open import NightOpen
from .night_queue import Queue, QueueOf
from .night_stops import NightStops
from .process import too_late
from .repo_facts import MergeMethods
from .say import Say
from .settings import repo_dir, settings_lines
from .stops import NetworkError, Stopped, crash
from .text import clip
from .ticket_branch import TicketBranch
from .ticket_files import TicketFiles
from .tickets import Tickets
from .view import View

# how a start of a night goes: `continued`, the date of the cut-off night it continues, if
# any; `default`, the repo's default branch, which each night starts from; `cap`, tickets at
# once on the machine
NightStart = collections.namedtuple(
    "NightStart", "continued default cap", defaults=(None, "main", CAP)
)

# the parts of a night, each a plain object built once (build_parts()), and what they share:
# its settings (`of`, a NightOf), its `folder`, its `view` and its tickets' records (`tickets`)
NightParts = collections.namedtuple(
    "NightParts",
    "of folder view tickets say github stops agent_runs queue ticket_branch files cleanup opener board "
    "end_report flow",
)


def build_parts(of, folder, view, tickets, github=None, launch=None):
    """The parts of the night `of` (a NightOf), each given only what it reads: they share
    `folder`, `view`, `tickets` (whose lock is the night's one lock), `github` (else the real
    one) and the agent runs' `launch` (else the real claude -p). Return a NightParts."""
    lock = tickets.lock
    say = Say(view, folder, lock)  # night.log and the terminal
    github = github or GitHub(
        log=lambda msg: say.log(msg, kind=StopKind.GITHUB), too_late=too_late, waiting=view.waiting
    )
    stops = NightStops(say, tickets, github, of.base, lock)
    # each claude -p, its temp folder, usage-limit waits
    runs_of = AgentRunsOf(of.cfg, lock, stops.stopping, mark_of(of.repo, of.date))
    agent_runs = AgentRuns(say, view, folder, tickets, runs_of, launch)
    # which tickets start, and the machine slots they hold
    queue = Queue(say, view, tickets, github, stops, QueueOf(agent_runs, of.cap, lock))
    ticket_branch = TicketBranch(view, github, folder, of)  # rebase, push, PR
    files = TicketFiles(say, github, folder, tickets, of.base)  # the handoff files of a worktree
    cleanup = Cleanup(say, github, folder, tickets, of)  # tickets undone, worktrees, labels
    opener = NightOpen(say, view, github, folder, of)  # everything before the first ticket
    board = Board(say, view, of, BoardOf(lock, tickets, queue, agent_runs, stops, opener))
    end_report = EndReport(say, view, github, folder, of, board)
    flow = Flow(
        FlowParts(
            say=say,
            view=view,
            tickets=tickets,
            github=github,
            folder=folder,
            stops=stops,
            agent_runs=agent_runs,
            queue=queue,
            ticket_branch=ticket_branch,
            files=files,
            cleanup=cleanup,
            opener=opener,
            end_report=end_report,
        ),
        of,
    )
    return NightParts(
        of=of,
        folder=folder,
        view=view,
        tickets=tickets,
        say=say,
        github=github,
        stops=stops,
        agent_runs=agent_runs,
        queue=queue,
        ticket_branch=ticket_branch,
        files=files,
        cleanup=cleanup,
        opener=opener,
        board=board,
        end_report=end_report,
        flow=flow,
    )


class Night:
    """One night: it builds its parts (build_parts()), runs its flow, and ends it cleanly on
    Ctrl+C, a lost network or a crash."""

    def __init__(self, parts, continued=None):
        """A night run by its `parts` (a NightParts, see build_parts()); `continued`: the date
        of the cut-off night it continues, if any."""
        self.parts, self.continued = parts, continued
        self.folder, self.view, self.tickets = parts.folder, parts.view, parts.tickets
        self.lock = parts.tickets.lock  # one lock for every part: the log, the results, the queue

    @classmethod
    def open(cls, repo, date, cfg, sources, methods, start=None):
        """A night of `repo` from facts start_night() read, with its parts built: no network
        here. `start` (a NightStart) says how this start of it goes."""
        continued, default, cap = start or NightStart()
        # the script merges each PR itself once its checks pass: no auto-merge, no ruleset
        of = NightOf(repo, date, f"night/{date}", default, cap, cfg, sources, MergeMethods(methods))
        folder = NightFolder(repo_dir(Path.home(), repo) / date)
        folder.runs.mkdir(parents=True, exist_ok=True)
        view = View()  # what each ticket is doing now, and the terminal
        for r in folder.read_runs():  # an earlier start of this night's runs
            view.spend(int(r.key) if r.key.isdigit() else r.key, r.cost)
        tickets = Tickets.read(folder.results, threading.Lock())
        pid = nights.night_running(tickets.data)
        if pid:
            sys.exit(f"night-flow: the night of {date} is still running (pid {pid})")
        return cls(build_parts(of, folder, view, tickets), continued)

    def run(self):
        """Run tonight's queue, then the review and the report. Ctrl+C stops it cleanly."""
        say, of, folder = self.parts.say, self.parts.of, self.folder
        # on a terminal one line, then the live board, whose header has the rest; night.log
        # and piped output get every line
        plain = not self.view.live
        say.log(f"log: {folder.log}; state and report in {folder.path}", plain)
        say.log("Ctrl+C stops the night", plain)
        for line in settings_lines(of.cfg, of.sources, of.repo):
            say.log(line, plain)
        if not plain:
            self.view.print(
                f"log and report: {folder.path} · settings: `night-flow config` · "
                "Ctrl+C stops the night"
            )
        for path in (folder.report, folder.page):  # an earlier start's: not done
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
        if self.continued:
            snap = folder.read_snapshot()
            merged = len(self.tickets.numbers("merged"))
            say.warn(f"continuing the night of {of.date} ({merged}/{len(snap['tickets'])} merged)")
        done = threading.Event()
        beat = threading.Thread(target=self.parts.board.heartbeat, args=(done,), daemon=True)
        beat.start()
        try:
            return self.parts.flow.run()
        except (KeyboardInterrupt, Stopped):
            return self.stopped_by_you()
        except NetworkError as e:  # GitHub out of reach for the night itself, not one ticket
            return self.cut_off_by(e)
        except Exception as e:  # any surprise still ends with a log, a report and labels
            return self.crashed(e)
        finally:
            done.set()
            beat.join(5)  # it gives the old screen back, if nothing did yet

    def cut_off_by(self, e):
        """A network error outlasted its tries outside any ticket (#237): stop the agents and
        leave the night as Ctrl+C does, with no end report and the tickets in flight still
        `running`, so `night-flow start --resume` continues it and runs them again."""
        self.halt()
        self.view.close()
        self.parts.say.log(f"NIGHT CUT OFF: network error: {e}", kind=StopKind.GITHUB)
        self.view.print(
            "Next: `night-flow start --resume` continues this night once GitHub answers; "
            "`night-flow report` shows the night so far."
        )
        return 1

    def crashed(self, e):
        """An unexpected error in the queue loop: its traceback goes to night.log, not the
        terminal; the agents stop, the tickets in flight stop with the label, the report says why."""
        _, flight = self.halt()
        with self.lock:
            append_raw(
                self.folder.log, "".join(traceback.format_exception(type(e), e, e.__traceback__))
            )
        # no full path: the reason also goes into comments on the issues
        reason = crash(f"unexpected error: {clip(str(e))} (traceback in night.log)")
        stops = self.parts.stops
        stops.stop_night(reason)
        for n in flight:
            stops.stop_ticket(
                n,
                reason,
                f"night-flow stopped the night ({self.parts.of.base}) while on this ticket:\n\n{reason}",
            )
        return self.parts.flow.end(review=False)

    def halt(self):
        """Start no new agent and stop the running ones; return them and the tickets in flight."""
        with self.lock:
            self.parts.stops.ctrl_c = True
            agents = self.parts.agent_runs.running()
            flight = sorted(self.parts.queue.running)
        for a in agents:
            stop_agent(a.process)
        return agents, flight

    def stopped_by_you(self):
        """After Ctrl+C: stop the agents, mark the tickets in flight stopped, say what's next."""
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl+C can't cut this short
        try:
            agents, flight = self.halt()
            self.view.close()  # the tickets in flight are stopping: their lines would be stale
            self.parts.say.log("Stopped by you")
            for n in flight:
                self.tickets.stopped_by_you(n)
            self.parts.cleanup.clean_stopped()
            self.view.print("\n".join(self.stop_lines(flight, agents)))
        finally:
            signal.signal(signal.SIGINT, old)
        return 130

    def stop_lines(self, flight, agents):
        if not flight:
            lines = ["No ticket was in flight."]
        else:
            lines = ["In flight, now stopped:"]
            for n in flight:
                r = self.tickets.data.get(str(n), {})
                pr = r.get("pr")
                lines.append(f"- #{n} {r.get('title', '')}" + (f" (PR {pr} is open)" if pr else ""))
        lines.append(
            "Next: `night-flow start --resume` continues this night"
            + (", and runs them again from the start" if flight else "")
            + "; `night-flow report` shows the night so far."
        )
        if any(a.ticket == "night" for a in agents):
            lines.append(
                "The night's review or its fix was running: `night-flow review` runs both again."
            )
        return lines
