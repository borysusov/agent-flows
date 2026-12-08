"""A night's agent runs: each `claude -p`, from its command line to its structured answer."""

import collections
import datetime
import functools
import json
import os
import re
import shutil
import subprocess
import threading
import time

from . import process
from .agent_processes import RUN_MARK, stop_agent, stop_marked
from .agent_step import run_step
from .core import (
    MONTHS,
    NO_CREDIT,
    PLUGIN,
    POLL,
    STATUS_SCHEMA,
    USAGE_LIMIT,
    USAGE_MARGIN,
    USAGE_WAITS,
)
from .follow_ups import give_follow_ups, keep_follow_ups
from .kinds import StopKind
from .preflight import claude_signed_in
from .process import too_late
from .stops import NightStop, Reason, Stopped, TicketStop
from .text import cut, step_name, who
from .worktrees import setup_env, worktree_env

# one running claude -p: `ticket` is its number, or "night" for the review and its fix;
# `kind` its step's run name (tests, build, ticket-review, fix, rebase, night-review); `start` a clock() time
Agent = collections.namedtuple("Agent", "ticket kind start process")

# what the launch runs: the claude -p command line `argv`, for `ticket` (its number, or "night")
# and `kind`, its step's run name
AgentCommand = collections.namedtuple("AgentCommand", "argv ticket kind")

# what a launch gives back: what the run printed (`stdout`, `stderr`), its exit `code`, and its
# wall time in ms, measured by night-flow
Ran = collections.namedtuple("Ran", "stdout stderr code wall_ms", defaults=(0,))

# what the agent runs read besides their parts: `cfg`, the night's settings (a ticket's own may
# replace them); the night's `lock`; `stopping()`, whether Ctrl+C is stopping the night; and
# `mark`, the RUN_MARK prefix of this night's runs (mark_of())
AgentRunsOf = collections.namedtuple("AgentRunsOf", "cfg lock stopping mark")

AGENT_RETRY = 60  # seconds before a failed claude -p runs once more: a network blip passes (#183)


def agent_cmd(cfg, prompt, kind, wt, schema=STATUS_SCHEMA):
    """The `claude -p` command line for one agent run in worktree `wt`."""
    # --strict-mcp-config drops the repo's own .mcp.json too, unless it is named here
    mcp = wt / ".mcp.json"
    return [
        "claude",
        "-p",
        prompt,
        *(["--mcp-config", str(mcp)] if mcp.exists() else []),
        # the agent reads the ticket from handoff("ticket"), never straight from GitHub
        "--disallowedTools",
        "Bash(git push:*)",
        "Bash(gh pr merge:*)",
        "Bash(gh issue:*)",
        "Bash(gh api:*)",
        # repo settings only, not the machine owner's own skills, hooks and MCP servers. Not --bare: it would
        # also skip night-flow's guard hook, which --plugin-dir loads.
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--plugin-dir",
        str(PLUGIN),
        "--model",
        cfg["model"],
        "--permission-mode",
        "auto",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(cfg["maxBudgetUsd"]),
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema),
    ]


def hit_budget(data):
    """A claude -p result that ended on --max-budget-usd."""
    return (
        data.get("subtype") == "error_max_budget_usd"
        or data.get("terminal_reason") == "budget_exhausted"
    )


def run_text(data):
    """A claude -p result's message and errors, as one string."""
    return f"{data.get('result') or ''} {' '.join(map(str, data.get('errors') or []))}"


def hit_usage_limit(data):
    """A claude -p result refused by the subscription's usage limit (not by maxBudgetUsd)."""
    return data.get("api_error") == "usage_limit_reached" or bool(
        USAGE_LIMIT.search(run_text(data))
    )


def usage_reset(data, at):
    """When the usage limit that refused this run resets, as a local time after `at`, or None.
    From rate_limit_info.resetsAt where claude -p gives it, else from the message text:
    "Claude AI usage limit reached|<epoch>" (older) or "... resets 3pm" / "resets Aug 8, 3:30pm"."""
    info = (data.get("api_error_params") or {}).get("rate_limit_info") or {}
    epoch = info.get("resetsAt")
    text = run_text(data)
    m = re.search(r"limit reached\|(\d{9,})", text)
    if not epoch and m:
        epoch = int(m.group(1))
    if epoch:
        return datetime.datetime.fromtimestamp(epoch)
    m = re.search(
        r"resets (?:at )?(?:([a-z]{3})\w* (\d{1,2}),? (?:at )?)?(\d{1,2})(?::(\d\d))?\s*([ap]m)?\b",
        text,
        re.I,
    )
    if not m or (not m.group(4) and not m.group(5)):  # a bare number is not a time
        return None
    month, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0) if half else int(hour)
    if hour > 23 or (month and month.lower() not in MONTHS):
        return None
    t = at.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
    if not month:
        return t if t > at else t + datetime.timedelta(days=1)
    try:
        t = t.replace(month=MONTHS.index(month.lower()) + 1, day=int(day))
        return t if t > at else t.replace(year=t.year + 1)
    except ValueError:  # no such day
        return None


class AgentRuns:
    """A night's agent runs: each one's command, its answer, the usage-limit waits, the
    retries, and its run file. `launch(cmd, wt)` runs one AgentCommand in the worktree `wt`
    and returns a Ran: the real one is ClaudeLaunch, the tests' a FakeLaunch."""

    def __init__(self, say, view, folder, tickets, of, launch=None):
        self.say, self.view, self.folder, self.tickets = say, view, folder, tickets
        self.of = of  # an AgentRunsOf: the night's settings, lock, Ctrl+C check and run mark
        self.launch = launch or ClaudeLaunch(say, folder, of)
        self.paused_until = None  # a usage limit's reset: no new ticket starts before it

    def run_step(self, step, ticket, cfg=None, trying=None, **kw):
        """One agent run for `step` on `ticket` (a Ticket) through run_step(), on `cfg` (the
        ticket's settings, else the night's); `trying` names a fix or rebase try on the board.
        Return Outcome. The follow-ups in its answer are kept for the report (#118)."""
        folder, lock = self.folder, self.of.lock
        give_follow_ups(folder, lock, ticket.worktree)
        ask = functools.partial(self.ask, cfg=cfg, trying=trying)
        outcome = run_step(ask, step, ticket, known=folder.known_failures(), **kw)
        keep_follow_ups(folder, lock, ticket.number, step.STEP.run, outcome.answer)
        return outcome

    def ask(self, ticket, prompt, kind, schema=STATUS_SCHEMA, cfg=None, trying=None):
        """One agent run on `ticket` (a Ticket: its number and worktree), on `cfg` (a ticket's own, else the night's); return its structured
        answer (status, message, ...). The agent answering blocked or question is the caller's
        to handle. claude -p itself failing:
        - maxBudgetUsd hit: TicketStop, only this ticket (or the review, or its fix) stops;
        - the usage limit: wait for its reset and run it again, or NightStop if that's too late;
        - out of credit (#241): NightStop at once;
        - anything else (a crash, the network, an API error): run once more after AGENT_RETRY;
          a second failure is a TicketStop, or a NightStop when claude is signed out (#183)."""
        n, wt = ticket.number, ticket.worktree
        cmd = AgentCommand(agent_cmd(cfg or self.of.cfg, prompt, kind, wt, schema), n, kind)
        label = f"{who(n)} {kind}"
        waits, failed = 0, False
        while waits < USAGE_WAITS:
            data, error, out = self.read(n, kind, self.run(cmd, wt, trying))
            trying = None  # the board names the try on its first run only
            if out is not None:
                return out
            if NO_CREDIT.search(run_text(data)):  # no second try: credit won't come back
                raise NightStop(
                    Reason(
                        StopKind.AGENT_ERROR,
                        "claude -p is out of credit: add credit to the API key's organization "
                        f"(Billing in the Claude Console), then start again ({cut(run_text(data).strip(), 200)})",
                    )
                )
            if error:
                self.failed(n, kind, error, failed)
                failed = True
                continue
            waits += 1
            self.wait_for_usage(label, usage_reset(data, process.now()))
        raise NightStop(
            Reason(StopKind.USAGE, f"usage limit: {label} still refused after {USAGE_WAITS} waits")
        )

    def run(self, cmd, wt, trying):
        """Launch `cmd` once in the worktree `wt`, with `trying` on the board, and keep its run
        file under runs/; return its Ran."""
        n, kind = cmd.ticket, cmd.kind
        self.say.events.run_started(n, kind)  # the report times each run from the log (#110)
        # the view's history keeps its time; a fix or rebase run says which try, for what
        self.view.doing(f"{step_name(n, kind)} agent running" + (f" ({trying})" if trying else ""))
        stamp = datetime.datetime.now().strftime("%H%M%S")
        r = self.launch(cmd, wt)
        self.view.doing(f"checking the {step_name(n, kind)} agent's work")
        self.folder.run_file(n, kind, stamp).write_text(
            with_wall_time(r.stdout or r.stderr, r.wall_ms)
        )
        return r

    def read(self, n, kind, r):
        """What run `r` of ticket `n`'s `kind` printed: (the claude -p result, else
        {"result": its stderr}; the error to run it once more for, else None; its structured
        answer, else None). Its cost goes to the log and the board. A maxBudgetUsd hit raises
        TicketStop."""
        try:
            data = json.loads(r.stdout)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            failed = f"claude -p exit {r.code}: {r.stderr.strip()[-500:]}"
            return {"result": r.stderr}, None if USAGE_LIMIT.search(r.stderr) else failed, None
        self.say.events.run_cost(n, kind, data.get("total_cost_usd", 0))
        self.view.spend(n, data.get("total_cost_usd"))
        out = data.get("structured_output")
        if not (r.code or data.get("is_error")) and isinstance(out, dict):
            return data, None, out
        if hit_budget(data):
            raise TicketStop(
                Reason(
                    StopKind.BUDGET,
                    f"{kind} agent run hit maxBudgetUsd (${self.of.cfg['maxBudgetUsd']})",
                )
            )
        failed = f"claude -p failed: {run_text(data).strip()[-500:]}"
        return data, None if hit_usage_limit(data) else failed, None

    def failed(self, n, kind, error, before):
        """claude -p failed with `error`: pause before the one more run, or, failed `before`
        too, stop the ticket; signed out, the night."""
        if not before:
            self.say.log(
                f"#{n} {kind} run failed, running it again in {AGENT_RETRY}s: {cut(error, 200)}",
                kind=StopKind.AGENT_ERROR,
            )
            process.pause(AGENT_RETRY)
            return
        if not claude_signed_in():
            raise NightStop(
                Reason(
                    StopKind.AGENT_ERROR,
                    "claude -p is not signed in. Run `claude auth login`, or for unattended "
                    f"nights `claude setup-token` and export CLAUDE_CODE_OAUTH_TOKEN ({error})",
                )
            )
        raise TicketStop(Reason(StopKind.AGENT_ERROR, f"{kind} agent run failed twice: {error}"))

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
        shutil.rmtree(self.folder.tmp(), ignore_errors=True)


def mark_of(repo, date):
    """The RUN_MARK prefix of the agent runs of the night of `repo` on `date`."""
    return f"{repo.replace('/', '-')}.{date}."


def run_mark(prefix, key=""):
    """The RUN_MARK `prefix` of a night's agent runs (mark_of()), or of one ticket's (`key`)."""
    return prefix + (f"{key}." if key != "" else "")


def agent_env(wt, setup=False):
    """What a command or agent run in the worktree `wt` runs with: its own venv (#116), and
    CI=1, so test tools skip watch modes and prompts (#223)."""
    return {**(setup_env(wt) if setup else worktree_env(wt)), "CI": "1"}


class ClaudeLaunch:
    """The real launch: runs one claude -p as a process of its own, with its ticket's temp
    folder, and stops whatever it left running. `agents`: each running one, by pid, for the
    board and for Ctrl+C."""

    def __init__(self, say, folder, of):
        self.say, self.folder = say, folder
        self.of = of  # an AgentRunsOf: the night's lock, Ctrl+C check and run mark
        self.agents = {}  # pid -> Agent of each running claude -p

    def __call__(self, cmd, wt):
        """Run `cmd` (an AgentCommand) in the worktree `wt`; return a Ran."""
        n, kind = cmd.ticket, cmd.kind
        tmp = self.folder.tmp(n)
        tmp.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%H%M%S")
        mark = f"{run_mark(self.of.mark, n)}{kind}-{stamp}-{threading.get_ident()}"
        # its own temp folder, and a mark every process it starts inherits (#109)
        env = {**os.environ, "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp), RUN_MARK: mark}
        # the worktree's own venv, never the owner's (#116)
        env = {k: v for k, v in {**env, **agent_env(wt)}.items() if v is not None}
        # its output goes to files, not pipes: a server the run leaves behind would hold a
        # pipe open, and the wait for the run's end would never end
        out, err = tmp / f".{kind}-{stamp}.out", tmp / f".{kind}-{stamp}.err"
        with self.of.lock, open(out, "w+") as fo, open(err, "w+") as fe:
            if self.of.stopping():  # with the check, so Ctrl+C sees every agent that starts
                raise Stopped
            # its own process group: Ctrl+C reaches only the script, which stops the whole group
            started = time.monotonic()
            p = subprocess.Popen(  # noqa: S603
                cmd.argv, cwd=wt, stdout=fo, stderr=fe, text=True, start_new_session=True, env=env
            )
            self.agents[p.pid] = Agent(n, kind, process.clock(), p)
        # Ctrl+C here (the review runs on the main thread) leaves it in self.agents, so
        # stopped_by_you stops it
        p.wait()
        wall_ms = round((time.monotonic() - started) * 1000)
        stdout, stderr = (f.read_text(errors="replace") for f in (out, err))
        for f in (out, err):
            f.unlink()
        with self.of.lock:
            self.agents.pop(p.pid, None)
        # what the run left running: anything with its mark, then its process group (#109)
        left = stop_marked(mark)
        stop_agent(p)
        if left:
            self.say.note(f"{who(n)} {kind} run left {left} process(es) running: stopped them")
        if self.of.stopping():
            raise Stopped
        return Ran(stdout, stderr, p.returncode, wall_ms)


def with_wall_time(text, wall_ms):
    """A run file's text with `wall_ms`, the run's wall time night-flow measured, beside the
    agent's own `duration_ms`, which can be far off (#256); text that isn't a JSON object
    is kept as it is."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict):
        return text
    return json.dumps({**data, "wall_ms": wall_ms})
