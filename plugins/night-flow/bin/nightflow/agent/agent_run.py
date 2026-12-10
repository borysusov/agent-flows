"""A night's agent runs: each `claude -p`, from its command line to its structured answer, with
the usage-limit waits, the one retry and its run file; and the temp folders of its tickets."""

import collections
import datetime
import functools
import json
import shutil

from .. import process
from ..core import NO_CREDIT, POLL, STATUS_SCHEMA, USAGE_LIMIT, USAGE_MARGIN, USAGE_WAITS
from ..folder.follow_ups import give_follow_ups, keep_follow_ups
from ..git.half_done import in_progress, undo_half_done
from ..github.preflight import claude_signed_in
from ..kinds import StopKind
from ..process import too_late
from ..stops import NightStop, Reason, Stopped, TicketStop
from ..text import cut, step_name, usd, who, whose
from .agent_command import AgentCommand, agent_cmd
from .agent_launch import AGENT_TIME_LIMIT, ClaudeLaunch, agent_env, run_mark
from .agent_output import forced, hit_budget, hit_usage_limit, run_text, usage_reset, with_wall_time
from .agent_processes import stop_marked
from .agent_step import run_step

# what the agent runs read besides their parts: `cfg`, the night's settings (a ticket's own may
# replace them); the night's `lock`; `stopping()`, whether Ctrl+C is stopping the night; and
# `mark`, the RUN_MARK prefix of this night's runs (mark_of())
AgentRunsOf = collections.namedtuple("AgentRunsOf", "cfg lock stopping mark")

# what one run printed, as the agent run reads it: `data`, the claude -p result (else
# {"result": its stderr}); `retry`, the error to run it once more for, else None; `answer`, its
# structured answer, else None. With neither, the usage limit refused it.
RunRead = collections.namedtuple("RunRead", "data retry answer", defaults=(None, None))

AGENT_RETRY = 60  # seconds before a failed claude -p runs once more: a network blip passes (#183)


class AgentRuns:
    """A night's agent runs: each one's command, its answer, the usage-limit waits, the
    retries, and its run file. `launch(cmd, wt)` runs one AgentCommand in the worktree `wt`
    and returns a Ran: the real one is ClaudeLaunch, the tests' a FakeLaunch."""

    def __init__(self, say, view, folder, tickets, of, launch=None):
        self.say, self.view, self.folder, self.tickets = say, view, folder, tickets
        self.of = of  # an AgentRunsOf: the night's settings, lock, Ctrl+C check and run mark
        self.launch = launch or ClaudeLaunch(say, folder, of)
        self.paused_until = None  # a usage limit's reset: no new ticket starts before it

    def step(self, step, ticket, cfg=None, trying=None, **kw):
        """One agent run for `step` on `ticket` (a Ticket) through run_step(), on `cfg` (the
        ticket's settings, else the night's); `trying` names a fix or rebase try on the board.
        Return Outcome. The follow-ups in its answer are kept for the report (#118)."""
        folder, lock = self.folder, self.of.lock
        give_follow_ups(folder, lock, ticket.worktree)
        ask = functools.partial(self.ask, cfg=cfg, trying=trying)
        outcome = run_step(ask, step, ticket, known=folder.read_failing_note(), **kw)
        keep_follow_ups(folder, lock, ticket.number, step.STEP.run, outcome.answer)
        return outcome

    def ask(self, ticket, prompt, kind, schema=STATUS_SCHEMA, cfg=None, trying=None):
        """One agent run on `ticket` (a Ticket: its number and worktree), on `cfg` (a ticket's
        own, else the night's); return its structured answer (status, message, ...). The agent
        answering blocked or question is the caller's to handle. claude -p itself failing:
        - maxBudgetUsd hit: TicketStop, only this ticket (or the review, or its fix) stops;
        - the usage limit: wait for its reset and run it again, or NightStop if that's too late;
        - out of credit (#241): NightStop at once;
        - anything else (a crash, the network, an API error, a run past its time limit): run
          once more after AGENT_RETRY;
          a second failure is a TicketStop, or a NightStop when claude is signed out (#183);
        - a blocked answer claude -p forced while a background command ran (#417): run once
          more; a second one is the answer."""
        n, wt = ticket.number, ticket.worktree
        cmd = AgentCommand(agent_cmd(cfg or self.of.cfg, prompt, kind, wt, schema), n, kind)
        label = whose(n, kind)
        waits, failed, rerun = 0, False, False
        while waits < USAGE_WAITS:
            before = in_progress(wt)
            ran = self.run(cmd, wt, trying)
            if ran.late:
                self.stopped_late(label, wt, before, ran)
            read = self.read(n, kind, ran)
            trying = None  # the board names the try on its first run only
            if read.answer is not None and not rerun and forced(read.data, read.answer):
                rerun = True
                self.say.log(
                    f"{label} run's answer was forced while a background command ran: "
                    "running it again",
                    kind=StopKind.AGENT_ERROR,
                )
                continue
            if read.answer is not None:
                return read.answer
            if NO_CREDIT.search(run_text(read.data)):  # no second try: credit won't come back
                raise NightStop(out_of_credit(read.data))
            if read.retry:
                self.failed(n, kind, read.retry, failed)
                failed = True
                continue
            waits += 1
            self.wait_for_usage(label, usage_reset(read.data, process.now()))
        raise NightStop(
            Reason(StopKind.USAGE, f"usage limit: {label} still refused after {USAGE_WAITS} waits")
        )

    def run(self, cmd, wt, trying):
        """Launch `cmd` once in the worktree `wt`, with `trying` on the board, and keep its run
        file under runs/; return its Ran."""
        n, kind = cmd.ticket, cmd.kind
        self.say.events.run_started(n, kind)  # the report times each run from the log (#110)
        # the view's history keeps its time; a fix or rebase run says which try, for what
        self.view.doing(f"{step_name(n, kind)} running" + (f" ({trying})" if trying else ""))
        stamp = datetime.datetime.now().strftime("%H%M%S")
        r = self.launch(cmd, wt)
        self.view.doing(f"checking the {step_name(n, kind)}'s work")
        self.folder.run_file(n, kind, stamp).write_text(
            with_wall_time(r.stdout or r.stderr, r.wall_ms)
        )
        return r

    def read(self, n, kind, r):
        """What run `r` of ticket `n`'s `kind` printed, as a RunRead. Its cost goes to the log
        and the board. A maxBudgetUsd hit raises TicketStop; a run the launch stopped at its
        time limit failed (#465)."""
        if r.late:
            limit = (
                f"claude -p ran past its time limit ({AGENT_TIME_LIMIT // 60} min) and was stopped"
            )
            return RunRead({"result": r.stderr}, limit)
        try:
            data = json.loads(r.stdout)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            failed = f"claude -p exit {r.code}: {r.stderr.strip()[-500:]}"
            return RunRead({"result": r.stderr}, None if USAGE_LIMIT.search(r.stderr) else failed)
        self.say.events.run_cost(n, kind, usd(data.get("total_cost_usd")))
        self.view.spend(n, data.get("total_cost_usd"))
        out = data.get("structured_output")
        if not (r.code or data.get("is_error")) and isinstance(out, dict):
            return RunRead(data, answer=out)
        if hit_budget(data):
            raise TicketStop(
                Reason(
                    StopKind.BUDGET,
                    f"{step_name(n, kind)} run hit maxBudgetUsd (${self.of.cfg['maxBudgetUsd']})",
                )
            )
        failed = f"claude -p failed: {run_text(data).strip()[-500:]}"
        return RunRead(data, None if hit_usage_limit(data) else failed)

    def stopped_late(self, label, wt, before, ran):
        """The launch stopped run `ran` at its time limit (#465): put back what it left half
        done in the worktree `wt` (in progress `before` it stays), so its retry starts clean,
        and log it with its time: a note, since its retry may still answer."""
        done = undo_half_done(wt, before)
        self.say.log(
            f"{label} run stopped at its time limit after {ran.wall_ms // 60000} min"
            + (f"; {', '.join(done)}" if done else "")
        )

    def failed(self, n, kind, error, before):
        """claude -p failed with `error`: pause before the one more run, or, failed `before`
        too, stop the ticket; signed out, the night."""
        if not before:
            self.say.log(
                f"{whose(n, kind)} run failed, running it again in {AGENT_RETRY}s: "
                f"{cut(error, 200)}",
                kind=StopKind.AGENT_ERROR,
            )
            process.pause(AGENT_RETRY)
            return
        if not claude_signed_in():
            raise NightStop(signed_out(error))
        failed = f"{step_name(n, kind)} run failed twice: {error}"
        raise TicketStop(Reason(StopKind.AGENT_ERROR, failed))

    def wait_for_usage(self, label, at):
        """A run hit the subscription's usage limit: wait for the reset (no new ticket starts
        meanwhile), or raise NightStop if it comes too late or its time is unknown."""
        if at is None:
            raise NightStop(Reason(StopKind.USAGE, "usage limit, reset time unknown"))
        late = too_late(at)
        if late:
            raise NightStop(Reason(StopKind.USAGE, f"usage limit, resets at {at:%H:%M}{late}"))
        with self.of.lock:
            self.paused_until = max(self.paused_until or at, at)
        self.say.note(
            f"{label}: usage limit, retrying at {at:%H:%M}; no new ticket starts before",
            warn=True,
            kind=StopKind.USAGE,
        )
        with self.view.waiting(f"usage limit, retrying at {at:%H:%M}"):
            while process.now() < at + USAGE_MARGIN:
                if self.of.stopping():
                    raise Stopped
                process.pause(min(POLL, (at + USAGE_MARGIN - process.now()).total_seconds()))

    def paused(self):
        """A usage limit hasn't reset yet."""
        with self.of.lock:
            return self.paused_until is not None and process.now() < self.paused_until

    def running(self):
        """The Agent of each claude -p running now, for the board and for Ctrl+C. The caller
        holds the night's lock."""
        return list(self.launch.agents.values())

    def env(self, wt, setup=False):
        """What a command or agent run in the worktree `wt` runs with (see agent_env())."""
        return agent_env(wt, setup)

    # -- temp folders and leftover processes (#109) ------------------------------
    def mark(self, key=""):
        """The RUN_MARK prefix of this night's agent runs, or of one ticket's (`key`)."""
        return run_mark(self.of.mark, key)

    def tmp(self, key):
        """A ticket's own temp folder (or the review's, key "night"): TMPDIR of its agents."""
        return self.folder.tmp(key)

    def open_tmp(self, key):
        shutil.rmtree(self.tmp(key), ignore_errors=True)
        self.tmp(key).mkdir(parents=True)

    def close_tmp(self, key):
        """The ticket ended (merged, stopped, or an error): stop what its agent runs left
        running, delete its temp folder, and record both for the report."""
        left = stop_marked(self.mark(key))
        folder = self.tmp(key)
        shutil.rmtree(folder, ignore_errors=True)
        done = "removed" if not folder.exists() else f"not removed: {folder} is still there"
        if left:
            self.say.note(f"{who(key)} stopped {left} process(es) its agents left running")
        if isinstance(key, int):
            self.tickets.note(key, tmp=done)

    def clear_tmp(self):
        """Temp folders and processes an earlier start of this night left (it died, or was
        cut off): none of its agents runs now, so they all go."""
        left = stop_marked(self.mark())
        if left:
            self.say.log(f"stopped {left} process(es) an earlier start of this night left running")
        shutil.rmtree(self.folder.tmps, ignore_errors=True)


def out_of_credit(data):
    """The night's stop when claude -p, whose result is `data`, is out of credit (#241)."""
    return Reason(
        StopKind.AGENT_ERROR,
        "claude -p is out of credit: add credit to the API key's organization (Billing in the "
        f"Claude Console), then start again ({cut(run_text(data).strip(), 200)})",
    )


def signed_out(error):
    """The night's stop when claude -p failed twice, last with `error`, and is signed out (#183)."""
    return Reason(
        StopKind.AGENT_ERROR,
        "claude -p is not signed in. Run `claude auth login`, or for unattended nights "
        f"`claude setup-token` and export CLAUDE_CODE_OAUTH_TOKEN ({error})",
    )
