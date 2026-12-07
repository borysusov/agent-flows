"""A night: its state, its run from start to report, and how it stops."""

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

from .core import (
    DEFAULTS,
    FILE_SOURCES,
    HEARTBEAT,
    LIMIT_GRACE,
    MAX_WAIT,
    NIGHT,
    NO_CI_QUICK,
    NO_CI_WAIT,
    QUEUE_FIELDS,
    QUEUE_LIMIT,
    STOP_LABEL,
    VIEW_EVERY,
    Stopped,
    clip,
    clock,
    cut,
    now,
    run,
    try_run,
)
from .github import GitHub, ci_workflows, protection_checks
from .issues import body_hash, signed
from .kinds import GAPS, crash, stop_kind
from .night_agents import AgentsMixin
from .night_build import BuildMixin
from .night_end import EndMixin
from .night_queue import QueueMixin
from .night_ship import ShipMixin
from .nightfiles import follow_up_line, merged_follow_ups, read_night, read_runs
from .preflight import (
    assigned_elsewhere,
    branch_line,
    branch_state,
    night_prs,
    no_ci_lines,
    stop_lines,
    unmerged_nights,
    warning_lines,
)
from .queue import lane
from .report import render_report
from .report_html import PAGE, write_html
from .settings import assets_error, repo_dir, settings_lines, settings_short
from .shipping import MergeMethods
from .tickets import Tickets
from .view import View, board_rows, summary_box
from .workspace import exclude_night_folder, night_running, repo_top, stop_agent


class Night(QueueMixin, BuildMixin, ShipMixin, AgentsMixin, EndMixin):
    def __init__(self, repo, date, cfg, sources, methods, continued=None, default="main"):
        """A night of `repo` from facts start_night() read: no network here. `continued`: the
        date of the cut-off night this start continues, if any. `default`: the repo's default
        branch, which each night starts from."""
        self.repo, self.date, self.continued, self.default = repo, date, continued, default
        self.base = f"night/{self.date}"
        self.cfg, self.sources = cfg, sources
        # the script merges each PR itself once its checks pass: no auto-merge, no ruleset
        self.methods = MergeMethods(methods)
        self.no_ci_wait = NO_CI_WAIT  # preflight shortens it in a repo with no workflow
        self.state = repo_dir(Path.home(), self.repo) / self.date
        (self.state / "runs").mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.deadline = None  # the datetime of cfg["deadline"], once the night starts
        self.paused_until = None  # a usage limit's reset: no new ticket starts before it
        self.view = View()  # what each ticket is doing now, and the terminal
        for r in read_runs(self.state):  # an earlier start of this night's runs
            self.view.spend(int(r.key) if r.key.isdigit() else r.key, r.cost)
        self.github = GitHub(
            log=lambda msg: self.log(msg, kind="github"),
            too_late=self.too_late,
            waiting=self.view.waiting,
        )
        self.running = {}  # number -> slot(): its lane, or SOLO
        self.lanes = {}  # number -> lane(): a parked solo ticket still holds its lane
        self.wake = threading.Event()  # a ticket thread ended: the loop need not sleep out its poll
        self.results = self._load_results()
        pid = night_running(self.results)
        if pid:
            sys.exit(f"night-flow: the night of {self.date} is still running (pid {pid})")
        self.stops = []  # night-level stops: once non-empty, no new tickets start
        self.budgets = {}  # worktree -> its FixBudget
        self.parked = set()  # tickets whose PR waits on CI: their machine slot is free (#115)
        self.agents = {}  # pid -> Agent of each running claude -p
        self.stopping = False  # Ctrl+C: no new agent starts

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
        """`text` as night-flow posts it: marked as night-flow's, the repo's attribution last."""
        return signed(text, self.cfg.get("attribution"))

    def skip(self, n, reason, comment=None):
        """A problem with one ticket: stop that ticket, the rest of the night goes on.
        Tickets it blocks stay blocked, because it stays open. `reason` is a Reason: its kind
        goes to results.json next to the text."""
        kind = getattr(reason, "kind", None) or stop_kind(reason)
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
        kind = getattr(reason, "kind", None) or stop_kind(reason)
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
        a reason), or None. With no deadline, a wait of up to MAX_WAIT is fine; a wait of up to
        LIMIT_GRACE always is, so a running ticket can still finish after the deadline."""
        if at - now() <= LIMIT_GRACE:
            return None
        if self.deadline:
            return f", after the deadline {self.cfg['deadline']}" if at > self.deadline else None
        hours = int(MAX_WAIT.total_seconds() // 3600)
        return f", more than {hours} h away" if at - now() > MAX_WAIT else None

    # -- start ---------------------------------------------------------------
    def preflight(self):
        """Before any agent runs: stop the night if it can't work, one line each; warn about
        what might hurt it, and go on (#112)."""
        stops = stop_lines(
            self.repo, self.base, f"night-start-{self.date}", self.default, self.github, run
        )
        workflows = ci_workflows(self.repo, self.github)
        self.ci = bool(workflows or self.cfg["requiredChecks"])  # else the tests here decide
        stops += filter(None, [assets_error(self.cfg["assetsBranch"], self.default)])
        stop, no_ci = no_ci_lines(workflows, self.cfg, self.local_tests(repo_top()))
        if stop:
            stops.append(stop)
        if stops:
            sys.exit("\n".join(f"night-flow: {line}" for line in stops))
        try_run("git", "fetch", "origin")  # the default branch and the earlier night branches
        lines = warning_lines(self.base, self.default, workflows, run)
        lines += unmerged_nights(self.default, self.base, self.github, run)
        for line in lines:
            self.warn(f"WARNING: {line}", kind="config")
        if no_ci:
            self.no_ci_wait = NO_CI_QUICK
            self.warn(no_ci)
        if self.methods[0] != "rebase":
            self.warn(f"rebase merging is off in this repo: night PRs merge with {self.methods[0]}")
        self.github.gh(
            "label",
            "create",
            STOP_LABEL,
            "--color",
            "d93f0b",
            "--force",
            "--description",
            "night-flow stopped on this ticket; see its comment",
        )
        self.github.gh(
            "label",
            "create",
            self.cfg["label"],
            "--color",
            "0e8a16",
            "--force",
            "--description",
            "checked by /night-flow:prep; night-flow builds it tonight",
        )

    def protection(self):
        """Add the checks classic branch protection requires on the night branch, once it
        exists, to those a ruleset requires: the night waits for each before it merges (#106).
        `requiredChecks` from a config file is the owner's list: it stays as it is."""
        found = protection_checks(self.repo, self.base, self.github)
        if not found or self.sources["requiredChecks"] in FILE_SOURCES:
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
                self.cfg["label"],
                "--json",
                QUEUE_FIELDS,
                "--limit",
                str(QUEUE_LIMIT),
            )
            for i in issues:
                i["labels"] = [x["name"] for x in i["labels"]]
            if any(i.get("assignees") for i in issues):
                for line in assigned_elsewhere(issues, self.login()):
                    self.warn(f"WARNING: {line}", kind="config")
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
        if getattr(self, "continued", None):
            snap = json.loads((self.state / "snapshot.json").read_text())
            merged = len(self.tickets.numbers("merged"))
            self.warn(
                f"continuing the night of {self.date} ({merged}/{len(snap['tickets'])} merged)"
            )
        done = threading.Event()
        beat = threading.Thread(target=self.heartbeat, args=(done,), daemon=True)
        beat.start()
        try:
            return self.run_queue()
        except (KeyboardInterrupt, Stopped):
            return self.stopped_by_you()
        except Exception as e:  # any surprise still ends with a log, a report and labels
            return self.crashed(e)
        finally:
            done.set()
            beat.join(5)  # it clears the live view, so the terminal ends on the report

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
        return self.finish(review=False)

    def heartbeat(self, done):
        """What each ticket is doing: on a terminal, the live view every VIEW_EVERY seconds;
        every HEARTBEAT seconds the same as plain lines, to night.log and, with no live view,
        to the terminal."""
        live = self.view.live
        last = clock()
        while not done.wait(VIEW_EVERY if live else HEARTBEAT):
            with self.lock:
                agents = list(self.agents.values())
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
        cfg = getattr(self, "cfg", DEFAULTS)
        with self.lock:
            results = {k: dict(v) for k, v in self.results.items()}
            running, agents = set(self.running), list(self.agents.values())
            stops = list(self.stops)
        head = (getattr(self, "repo", ""), getattr(self, "date", ""), cfg["cap"], cfg["model"])
        snap = getattr(self, "snap", None)
        sources = getattr(self, "sources", None)
        settings = settings_short(cfg, sources) if sources else ""
        return self.view.board(head, snap, results, running, agents, stops, settings)

    def screen(self):
        """The live view's rows for this terminal: at most two thirds of its height, so a
        few log lines above stay in sight."""
        size = shutil.get_terminal_size()
        return board_rows(
            self.board(), clock(), self.view.style, size.columns - 1, max(size.lines * 2 // 3, 5)
        )

    def halt(self):
        """Start no new agent and stop the running ones; return them and the tickets in flight."""
        with self.lock:
            self.stopping = True
            agents = list(self.agents.values())
            flight = sorted(self.running)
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
            self.clean_stopped()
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
        default = getattr(self, "default", "main")
        try:
            state = branch_state(self.base, default, night_prs(default, self.github), run)
        except RuntimeError as e:
            self.log(f"can't tell if {self.base} is on {default}: {e}")
            return
        self.record(NIGHT, nightBranch=state)

    def finish(self, review=True):
        """The review if any ticket merged, then the report; return the exit code."""
        if review and self.tickets.numbers("merged"):
            self.review()
        self.clean_stopped()
        self.clear_worktrees()
        self.clear_labels()
        self.person_commits()
        self.clear_tmp()
        self.branch_state()
        (self.state / "report.md").write_text(render_report(self.state))
        page = write_html(self.state) or self.state / "report.md"
        paths = f"Page: {page}\nMarkdown: {self.state / 'report.md'}"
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
