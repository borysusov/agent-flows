"""A night: its state, its run from start to report, and how it stops."""

import collections
import contextlib
import datetime
import json
import re
import shutil
import signal
import sys
import threading
import traceback
from pathlib import Path

from .agent_processes import stop_agent
from .cleanup import Cleanup
from .core import (
    CAP,
    HEARTBEAT,
    MAX_WAIT,
    NIGHT,
    NO_CI_WAIT,
    QUEUE_FIELDS,
    QUEUE_LIMIT,
    STOP_LABEL,
    TONIGHT,
    VIEW_EVERY,
)
from .errors import NetworkError, Stopped
from .flow import Flow
from .github import GitHub, protection_checks
from .issues import body_hash, signed
from .kinds import GAPS, crash
from .night_agents import AgentRunner
from .night_folders import night_running
from .night_queue import Queue
from .night_ship import Shipper
from .nightfiles import follow_up_line, merged_follow_ups, read_night, read_runs
from .preflight import (
    LAPTOP,
    PreflightOf,
    branch_line,
    branch_state,
    night_prs,
    run_preflight,
)
from .process import clock, now, run
from .queue import lane
from .report import render_report
from .report_html import PAGE, write_html
from .settings import repo_dir, settings_lines, settings_short
from .shipping import MergeMethods
from .text import clip, cut
from .ticket_files import TicketFiles
from .tickets import Tickets
from .view import View, board_rows, summary_box
from .worktrees import exclude_night_folder, repo_top

# how a start of a night goes: `continued`, the date of the cut-off night it continues, if
# any; `default`, the repo's default branch, which each night starts from; `cap`, tickets at
# once on the machine
NightStart = collections.namedtuple(
    "NightStart", "continued default cap", defaults=(None, "main", CAP)
)


class Night:
    """One night: its state (log, notes, records, stops, Ctrl+C, a crash), and the parts that
    run it, each a plain object: the agent runner, the queue, the shipper, the ticket files,
    the cleanup, and the flow that tells the night as a story."""

    def __init__(self, repo, date, cfg, sources, methods, start=None):
        """A night of `repo` from facts start_night() read: no network here. `start` (a
        NightStart) says how this start of it goes."""
        start = start or NightStart()
        self.repo, self.date = repo, date
        self.continued, self.default, cap = start
        self.base = f"night/{self.date}"
        self.cfg, self.sources, self.cap = cfg, sources, cap
        # the script merges each PR itself once its checks pass: no auto-merge, no ruleset
        self.methods = MergeMethods(methods)
        self.no_ci_wait = NO_CI_WAIT  # a PR with no check by then stops (#262)
        self.state = repo_dir(Path.home(), self.repo) / self.date
        (self.state / "runs").mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()  # one lock for every part: the log, the results, the queue
        self.view = View()  # what each ticket is doing now, and the terminal
        for r in read_runs(self.state):  # an earlier start of this night's runs
            self.view.spend(int(r.key) if r.key.isdigit() else r.key, r.cost)
        self.github = GitHub(
            log=lambda msg: self.log(msg, kind="github"),
            too_late=self.too_late,
            waiting=self.view.waiting,
        )
        self.results = self._load_results()
        pid = night_running(self.results)
        if pid:
            sys.exit(f"night-flow: the night of {self.date} is still running (pid {pid})")
        self.snap = None  # the queue as the night started (open_night): its tickets and texts
        self.stops = []  # night-level stops: once non-empty, no new tickets start
        self.stopping = False  # Ctrl+C: no new agent starts
        self.runner = AgentRunner(self)  # each claude -p, its temp folder, usage-limit waits
        self.queue = Queue(
            self, self.runner
        )  # which tickets start, and the machine slots they hold
        self.shipper = Shipper(self)  # a ticket's branch on GitHub: push, PR, checks, merge
        self.files = TicketFiles(self)  # the handoff files of a worktree
        self.cleanup = Cleanup(self)  # tickets undone, worktrees and labels cleared
        self.flow = Flow(self)  # the night as a story, and every decision in it

    # -- bookkeeping ---------------------------------------------------------
    def log(self, msg, terminal=True, kind=None):
        """A timed line to night.log, and to the terminal unless the live view shows it. A
        notable event's `kind` (a GAPS key) goes in night.log after the time, as "[ci]"."""
        at = f"{datetime.datetime.now():%H:%M:%S}"
        if terminal:
            self.view.print(f"{at} {msg}")
        if kind not in GAPS:  # a typo (a test checks every kind): untagged, sorted by its words
            kind = None
        tag = f"[{kind}] " if kind else ""
        with self.lock, open(self.state / "night.log", "a") as f:
            f.write(f"{at} {tag}{msg}\n")

    def note(self, line, warn=False, kind=None):
        """A log line that also shows on the board under this thread's ticket (#103), without
        its leading "#<n> "; `warn` marks it yellow, and keeps it on a merged ticket."""
        self.log(line, kind=kind)
        self.view.note(self.view.key(), re.sub(r"^#\d+ ", "", line), warn)

    def warn(self, line, terminal=True, kind=None):
        """A log line about the whole night that also shows under the board's header."""
        self.log(line, terminal, kind=kind)
        self.view.warn(re.sub(r"^WARNING: ", "", line))

    def _load_results(self):
        return Tickets.read(self.state / "results.json").data

    @property
    def tickets(self):
        """This night's ticket record: its results, results.json and its lock."""
        return Tickets(self.results, self.state / "results.json", self.lock)

    def record(self, n, **fields):
        """Plain fields of ticket `n`, or of the night (NIGHT); a status goes by a transition."""
        if n == NIGHT:
            self.tickets.note_night(**fields)
        else:
            self.tickets.note(n, **fields)

    def signed(self, text):
        """`text` as night-flow posts it: marked as night-flow's, its own line last."""
        return signed(text)

    def skip(self, n, reason, comment=None):
        """A problem with one ticket: stop that ticket, the rest of the night goes on.
        Tickets it blocks stay blocked, because it stays open. `reason` is a Reason: its kind
        goes to results.json next to the text."""
        kind = getattr(reason, "kind", "stop")
        if not self.tickets.stopped(n, reason, kind):  # stopped by you, or merged, already
            self.log(f"#{n} would stop now ({cut(reason, 100)}), but it already ended")
            return
        self.log(f"TICKET STOPPED: #{n} {reason}", kind=kind)
        self.github.quiet(
            "issue",
            "comment",
            str(n),
            "--body",
            self.signed(
                comment
                or f"night-flow stopped on this ticket ({self.base}); the rest of the night "
                f"went on:\n\n{reason}"
            ),
            retry=False,
        )
        self.github.quiet("issue", "edit", str(n), "--add-label", STOP_LABEL)

    def stop_night(self, reason, n=None):
        """A problem with the whole night (setup, claude -p itself, new issues): start no new tickets."""
        kind = getattr(reason, "kind", "stop")
        with self.lock:
            self.stops.append(reason)
        if n:
            self.skip(
                n, reason, f"night-flow stopped the night ({self.base}) on this ticket:\n\n{reason}"
            )
        self.tickets.stop_night(reason, kind)
        self.log(f"NIGHT STOPPED: {reason}", kind=kind)

    def too_late(self, at):
        """Why waiting until `at` for a limit to reset would end the night instead (the tail of
        a reason), or None. A wait of up to MAX_WAIT is fine."""
        hours = int(MAX_WAIT.total_seconds() // 3600)
        return f", more than {hours} h away" if at - now() > MAX_WAIT else None

    # -- start ---------------------------------------------------------------
    def preflight(self):
        """Before any agent runs: stop the night if it can't work, one line each; warn about
        what might hurt it, and go on (#112)."""
        of = PreflightOf(
            self.repo, self.date, self.default, self.cfg, self.methods, repo_top(), Path.home()
        )
        found = run_preflight(of, self.github, run)
        for line in found.warnings:
            self.warn(f"WARNING: {line}", kind=None if line == LAPTOP else "config")
        if found.stops:
            sys.exit("\n".join(f"STOP: {line}" for line in found.stops))
        if found.ci_names:
            self.log(f"CI: {', '.join(found.ci_names)}")

    def protection(self):
        """Add the checks classic branch protection requires on the night branch, once it
        exists, to those a ruleset requires: the night waits for each before it merges (#106).
        `requiredChecks` from the per-repo file is the owner's list: it stays as it is."""
        found = protection_checks(self.repo, self.base, self.github)
        if not found or self.sources["requiredChecks"] == "per-repo":
            return
        have = set(self.cfg["requiredChecks"] or [])
        if set(found) <= have:
            return
        self.cfg["requiredChecks"] = sorted(have | set(found))
        self.sources["requiredChecks"] = (
            "ruleset, branch protection" if have else "branch protection"
        )
        self.log(f"branch protection on {self.base} requires: {', '.join(found)}")

    def open_night(self):
        run("git", "fetch", "origin", "--tags")
        if run("git", "ls-remote", "--heads", "origin", self.base):
            self.log(f"reusing {self.base}", not self.view.live)
        else:
            sha = run("git", "rev-parse", f"origin/{self.default}")
            run(
                "git",
                "push",
                "origin",
                f"{sha}:refs/tags/night-start-{self.date}",
                f"{sha}:refs/heads/{self.base}",
            )
            self.log(
                f"created {self.base} and tag night-start-{self.date} at {sha[:7]}",
                not self.view.live,
            )
        run("git", "fetch", "origin", "--tags")
        exclude_night_folder()
        snap = self.state / "snapshot.json"
        if not snap.exists():
            issues = self.github.json(
                "issue",
                "list",
                "--state",
                "open",
                "--label",
                TONIGHT,
                "--json",
                QUEUE_FIELDS,
                "--limit",
                str(QUEUE_LIMIT),
            )
            for i in issues:
                i["labels"] = [x["name"] for x in i["labels"]]
            snap.write_text(
                json.dumps(
                    {
                        "started": datetime.datetime.now(datetime.timezone.utc).strftime(
                            "%Y-%m-%dT%H:%M:%SZ"
                        ),
                        "tickets": sorted(i["number"] for i in issues),
                        "bodies": {str(i["number"]): body_hash(i["body"]) for i in issues},
                        "titles": {str(i["number"]): i["title"] for i in issues},
                        "lanes": {str(i["number"]): lane(i) for i in issues},
                    }
                )
            )
        self.snap = json.loads(snap.read_text())
        return self.snap

    def run(self):
        """Run tonight's queue, then the review and the report. Ctrl+C stops it cleanly."""
        # on a terminal one line, then the live board, whose header has the rest; night.log
        # and piped output get every line
        plain = not self.view.live
        self.log(f"log: {self.state / 'night.log'}; state and report in {self.state}", plain)
        self.log("Ctrl+C stops the night", plain)
        for line in settings_lines(self.cfg, self.sources, self.repo):
            self.log(line, plain)
        if not plain:
            self.view.print(
                f"log and report: {self.state} · settings: `night-flow config` · "
                "Ctrl+C stops the night"
            )
        for name in ("report.md", PAGE):  # from an earlier start: this one isn't done
            with contextlib.suppress(FileNotFoundError):
                (self.state / name).unlink()
        if self.continued:
            snap = json.loads((self.state / "snapshot.json").read_text())
            merged = len(self.tickets.numbers("merged"))
            self.warn(
                f"continuing the night of {self.date} ({merged}/{len(snap['tickets'])} merged)"
            )
        done = threading.Event()
        beat = threading.Thread(target=self.heartbeat, args=(done,), daemon=True)
        beat.start()
        try:
            return self.flow.run()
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
        self.log(f"NIGHT CUT OFF: network error: {e}", kind="github")
        self.view.print(
            "Next: `night-flow start --resume` continues this night once GitHub answers; "
            "`night-flow report` shows the night so far."
        )
        return 1

    def crashed(self, e):
        """An unexpected error in the queue loop: its traceback goes to night.log, not the
        terminal; the agents stop, the tickets in flight stop with the label, the report says why."""
        _, flight = self.halt()
        with self.lock, open(self.state / "night.log", "a") as f:
            f.write("".join(traceback.format_exception(type(e), e, e.__traceback__)))
        # no full path: the reason also goes into comments on the issues
        reason = crash(f"unexpected error: {clip(str(e))} (traceback in night.log)")
        self.stop_night(reason)
        for n in flight:
            self.skip(
                n,
                reason,
                f"night-flow stopped the night ({self.base}) while on this ticket:\n\n{reason}",
            )
        return self.flow.end(review=False)

    def heartbeat(self, done):
        """What each ticket is doing: on a terminal, the live view every VIEW_EVERY seconds;
        every HEARTBEAT seconds the same as plain lines, to night.log and, with no live view,
        to the terminal."""
        live = self.view.live
        last = clock()
        while not done.wait(VIEW_EVERY if live else HEARTBEAT):
            with self.lock:
                agents = list(self.runner.agents.values())
            lines = self.view.lines(agents)
            if live:
                self.view.draw(self.screen())
            if not live or clock() - last >= HEARTBEAT:
                last = clock()
                for line in lines:
                    self.log(line, terminal=not live)
        self.view.close()

    def board(self):
        """What the live view shows now."""
        with self.lock:
            results = {k: dict(v) for k, v in self.results.items()}
            running, agents = set(self.queue.running), list(self.runner.agents.values())
            stops = list(self.stops)
        settings = settings_short(self.cfg, self.sources)
        head = (self.repo, self.date, self.cap, self.cfg["model"], settings)
        return self.view.board(head, self.snap, results, running, agents, stops)

    def screen(self):
        """The live view's rows for this terminal: at most two thirds of its height, so a
        few log lines above stay in sight."""
        size = shutil.get_terminal_size()
        return board_rows(
            self.board(), clock(), self.view.style, size.columns - 1, max(size.lines * 2 // 3, 5)
        )

    def halted(self):
        """Whether Ctrl+C is stopping the night: a setup command stops too."""
        return self.stopping

    def halt(self):
        """Start no new agent and stop the running ones; return them and the tickets in flight."""
        with self.lock:
            self.stopping = True
            agents = list(self.runner.agents.values())
            flight = sorted(self.queue.running)
        for a in agents:
            stop_agent(a.process)
        return agents, flight

    def stopped_by_you(self):
        """After Ctrl+C: stop the agents, mark the tickets in flight stopped, say what's next."""
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl+C can't cut this short
        try:
            agents, flight = self.halt()
            self.view.close()  # the tickets in flight are stopping: their lines would be stale
            self.log("Stopped by you")
            for n in flight:
                self.tickets.stopped_by_you(n)
            self.cleanup.clean_stopped()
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
                r = self.results.get(str(n), {})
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

    def branch_state(self):
        """Record whether the night branch is on the default branch yet, with its PR (#120):
        a merged ticket's issue closes, but its code isn't on the default branch until then."""
        if not self.tickets.numbers("merged"):
            return
        try:
            state = branch_state(self.base, self.default, night_prs(self.default, self.github), run)
        except RuntimeError as e:
            self.log(f"can't tell if {self.base} is on {self.default}: {e}")
            return
        self.record(NIGHT, nightBranch=state)

    def report(self):
        """Write the report, print where it is (on a terminal, the night in a box), and
        return the exit code: 1 after any stop."""
        (self.state / "report.md").write_text(render_report(self.state))
        page = write_html(self.state) or self.state / "report.md"
        paths = f"Page: {page}\nMarkdown: {self.state / 'report.md'}"
        self.view.close()  # the old screen back: the summary goes below its output (#245)
        # never the full report, piped too: it is in its files (#110)
        if self.view.fancy:  # on a terminal, the night in a box
            width = shutil.get_terminal_size().columns - 1
            branch = (self.results.get(NIGHT) or {}).get("nightBranch")
            follow = [follow_up_line(f) for f in merged_follow_ups(read_night(self.state).follow)]
            box = summary_box(
                self.board(),
                page,
                self.view.style,
                width,
                branch_line(branch) if branch else None,
                follow,
            )
            self.view.print("\n" + "\n".join(box))
        self.view.print(f"{paths}\nNext: `/night-flow:morning`")
        # any stop, this start's or an earlier start's of the same night
        return 1 if self.stops or self.tickets.any_stop() else 0
