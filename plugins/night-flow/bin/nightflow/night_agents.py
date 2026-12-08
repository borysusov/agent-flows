"""A night's agent runs: the process, its temp folder, usage-limit waits."""

import collections
import datetime
import functools
import json
import os
import shutil
import subprocess
import threading
import time

from .agent_processes import RUN_MARK, stop_agent, stop_marked
from .agent_step import Shared, run_step
from .agents import Runner
from .core import POLL, STATUS_SCHEMA, USAGE_MARGIN, handoff
from .errors import NightStop, Stopped
from .kinds import Reason
from .nightfiles import (
    FOLLOW_UPS,
    follow_up_line,
    follow_ups,
    merged_follow_ups,
    resolved,
    write_json,
)
from .preflight import ALREADY_FAILING
from .process import clock, now, pause
from .protected_lines import broken
from .text import step_name, who
from .worktrees import setup_env, worktree_env

# one running claude -p: `ticket` is its number, or "night" for the review and its fix;
# `kind` its step's run name (tests, build, ticket-review, fix, rebase, night-review); `start` a clock() time
Agent = collections.namedtuple("Agent", "ticket kind start process")


class AgentRunner:
    """A night's agent runs: the process, its temp folder, usage-limit waits."""

    def __init__(self, night):
        self.night = night  # its log, view, lock and Ctrl+C
        self.agents = {}  # pid -> Agent of each running claude -p
        self.paused_until = None  # a usage limit's reset: no new ticket starts before it

    def claude(self, n, wt, prompt, kind, schema=STATUS_SCHEMA, cfg=None):
        """One agent run (see Runner.ask): tests replace this to script the agents."""
        runner = Runner(
            self.night.cfg,
            self.agent_run,
            self.wait_for_usage,
            self.night.log,
            self.night.view.spend,
        )
        return runner.ask(n, wt, prompt, kind, schema, cfg)

    def run_step(self, step, ticket, cfg=None, **kw):
        """One agent run for `step` on `ticket` (a Ticket) through the shared runner (see
        run_step()), on `cfg` (the ticket's settings, else the night's); return Outcome. The
        follow-ups in its answer are kept for the report (#118)."""
        state, lock = self.night.state, self.night.lock
        give_follow_ups(state, lock, ticket.worktree)
        ask = functools.partial(self.claude, cfg=cfg) if cfg else self.claude
        shared = Shared(self.broken, already_failing(state))
        outcome = run_step(ask, step, ticket, shared=shared, **kw)
        keep_follow_ups(state, lock, ticket.number, step.RUN, outcome.answer)
        return outcome

    def broken(self, wt, since, protected):
        """The test guard (see broken() outside the class): one seam tests replace."""
        return broken(wt, since, protected)

    def wait_for_usage(self, label, at):
        """A run hit the subscription's usage limit: wait for the reset (no new ticket starts
        meanwhile), or raise NightStop if it comes too late or its time is unknown."""
        if at is None:
            raise NightStop(Reason("usage", "usage limit, reset time unknown"))
        late = self.night.too_late(at)
        if late:
            raise NightStop(Reason("usage", f"usage limit, resets at {at:%H:%M}{late}"))
        with self.night.lock:
            self.paused_until = max(self.paused_until or at, at)
        self.night.note(
            f"{label}: usage limit, retrying at {at:%H:%M}; no new ticket starts before",
            warn=True,
            kind="usage",
        )
        with self.night.view.waiting(f"usage limit, retrying at {at:%H:%M}"):
            while now() < at + USAGE_MARGIN:
                if self.night.stopping:
                    raise Stopped
                pause(min(POLL, (at + USAGE_MARGIN - now()).total_seconds()))

    def paused(self):
        """A usage limit hasn't reset yet."""
        with self.night.lock:
            return self.paused_until is not None and now() < self.paused_until

    def env(self, wt, setup=False):
        """What a command or agent run in the worktree `wt` runs with: its own venv (#116), and
        CI=1, so test tools skip watch modes and prompts (#223)."""
        return {**(setup_env(wt) if setup else worktree_env(wt)), "CI": "1"}

    def agent_run(self, n, kind, wt, cmd):
        """Run one claude -p; save its output under runs/."""
        # the view's history keeps its time; a fix or rebase run says which try, for what
        trying = getattr(self.night.view.thread, "trying", None)
        self.night.view.thread.trying = None
        self.night.view.doing(
            f"{step_name(n, kind)} agent running" + (f" ({trying})" if trying else "")
        )
        tmp = self.tmp(n)
        tmp.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%H%M%S")
        mark = f"{self.mark(n)}{kind}-{stamp}-{threading.get_ident()}"
        # its own temp folder, and a mark every process it starts inherits (#109)
        env = {**os.environ, "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp), RUN_MARK: mark}
        # the worktree's own venv, never the owner's (#116)
        env = {k: v for k, v in {**env, **self.env(wt)}.items() if v is not None}
        # its output goes to files, not pipes: a server the run leaves behind would hold a
        # pipe open, and the wait for the run's end would never end
        out, err = tmp / f".{kind}-{stamp}.out", tmp / f".{kind}-{stamp}.err"
        with self.night.lock, open(out, "w+") as fo, open(err, "w+") as fe:
            if self.night.stopping:  # with the check, so Ctrl+C sees every agent that starts
                raise Stopped
            # its own process group: Ctrl+C reaches only the script, which stops the whole group
            started = time.monotonic()
            p = subprocess.Popen(  # noqa: S603
                cmd, cwd=wt, stdout=fo, stderr=fe, text=True, start_new_session=True, env=env
            )
            self.agents[p.pid] = Agent(n, kind, clock(), p)
        # Ctrl+C here (the review runs on the main thread) leaves it in self.agents, so
        # stopped_by_you stops it
        p.wait()
        wall_ms = round((time.monotonic() - started) * 1000)
        stdout, stderr = (f.read_text(errors="replace") for f in (out, err))
        for f in (out, err):
            f.unlink()
        with self.night.lock:
            self.agents.pop(p.pid, None)
        # what the run left running: anything with its mark, then its process group (#109)
        left = stop_marked(mark)
        stop_agent(p)
        if left:
            self.night.note(f"{who(n)} {kind} run left {left} process(es) running: stopped them")
        if self.night.stopping:
            raise Stopped
        self.night.view.doing(f"checking the {step_name(n, kind)} agent's work")
        (self.night.state / "runs" / f"{n}-{kind}-{stamp}.json").write_text(
            with_wall_time(stdout or stderr, wall_ms)
        )
        return subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)

    # -- temp folders and leftover processes (#109) ------------------------------
    def mark(self, key=""):
        """The RUN_MARK prefix of this night's agent runs, or of one ticket's (`key`)."""
        night = f"{self.night.repo.replace('/', '-')}.{self.night.date}."
        return night + (f"{key}." if key != "" else "")

    def tmp(self, key):
        """A ticket's own temp folder (or the review's, key "night"): TMPDIR of its agents."""
        return self.night.state / "tmp" / str(key)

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
            self.night.note(f"{who(key)} stopped {left} process(es) its agents left running")
        if isinstance(key, int):
            self.night.record(key, tmp=done)

    def clear_tmp(self):
        """Temp folders and processes an earlier start of this night left (it died, or was
        cut off): none of its agents runs now, so they all go."""
        left = stop_marked(self.mark())
        if left:
            self.night.log(
                f"stopped {left} process(es) an earlier start of this night left running"
            )
        shutil.rmtree(self.night.state / "tmp", ignore_errors=True)


def give_follow_ups(state, lock, wt):
    """Before an agent run: the night's open follow-ups (in its folder `state`) into the
    worktree `wt`, for the agent to name those its change addressed (#249)."""
    path, md = state / FOLLOW_UPS, wt / handoff("follow-ups")
    with lock:
        open_ = merged_follow_ups(json.loads(path.read_text()) if path.exists() else [])
    if open_:
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("".join(f"- {follow_up_line(f)}\n" for f in open_))
    elif md.exists():
        md.unlink()


def already_failing(state):
    """The checks already failing on the default branch before the night in `state`, for an
    agent's prompt (#254), or ""."""
    known = state / ALREADY_FAILING
    return known.read_text() if known.is_file() else ""


def keep_follow_ups(state, lock, n, step, answer):
    """The follow-ups an agent run for `step` (its run name) on ticket `n` noted, and those it
    resolved, kept in the night's `state` for the report (#118). The field stays "role", as
    older nights' follow-ups.json have it."""
    path = state / FOLLOW_UPS
    found = [{"ticket": n, "role": step, "resolved": t} for t in resolved(answer)]
    found += [{"ticket": n, "role": step, **f} for f in follow_ups(answer)]
    if found:
        with lock:
            kept = json.loads(path.read_text()) if path.exists() else []
            write_json(path, kept + found)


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
