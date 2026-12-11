"""The real launch of one agent run: `claude -p` as a process of its own, in its ticket's temp
folder, with a mark every process it starts inherits, so what it leaves running is stopped."""

import collections
import datetime
import os
import subprocess
import threading
import time

from .. import process
from ..git.worktrees import setup_env, worktree_env
from ..stops import Stopped
from ..text import whose
from .agent_output import Ran
from .agent_processes import RUN_MARK, stop_agent, stop_marked

# one running claude -p: `ticket` is its number, or "night" for the review and its fix;
# `kind` its step's run name (tests, build, ticket-review, review-fix, ci-fix, rebase, night-review,
# night-fix); `start` a clock() time; `now` the file its Bash hook keeps its command in (#425)
Agent = collections.namedtuple("Agent", "ticket kind start process now", defaults=(None,))


NOW = "NIGHT_FLOW_NOW"  # hooks/now.py writes each Bash command the agent starts to this file


def running_command(agent):
    """The last command `agent` (an Agent) started, on one line; None before its first."""
    try:
        text = agent.now.read_text() if agent.now else ""
    except OSError:
        return None
    return " ".join(text.split()) or None


# what every claude -p runs with (#417): no background commands, whose wait would end the turn
# and force an early answer, and a foreground command (a slow check) may run up to 30 minutes
FOREGROUND = {
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "BASH_DEFAULT_TIMEOUT_MS": str(30 * 60 * 1000),
    "BASH_MAX_TIMEOUT_MS": str(30 * 60 * 1000),
}


# the longest one claude -p may run (#465): a run that stalls (a hung API stream, an MCP server
# that never starts) is stopped here and counts as a failed run, so its ticket ends
AGENT_TIME_LIMIT = 3 * 60 * 60  # seconds


def mark_of(repo, date):
    """The RUN_MARK prefix of the agent runs of the night of `repo` on `date`."""
    return f"{repo.replace('/', '-')}.{date}."


def run_mark(prefix, key=""):
    """The RUN_MARK `prefix` of a night's agent runs (mark_of()), or of one ticket's (`key`)."""
    return prefix + (f"{key}." if key != "" else "")


def agent_env(wt, setup=False):
    """What a command or agent run in the worktree `wt` runs with: its own venv (#116), and
    CI=1, so test tools skip watch modes and prompts (#223), and git that signs no commit."""
    return {**(setup_env(wt) if setup else worktree_env(wt)), "CI": "1", **unsigned()}


def unsigned():
    """git config, added through the environment after any the owner set there, that signs no
    commit: the owner's gpg would wait on a pinentry no one sees, in an agent's commit or its
    `git rebase --continue` (#464). A count that isn't a number, which git refuses, starts
    again at 0; git before 2.31 reads only GIT_CONFIG_PARAMETERS, so it goes there too."""
    count = os.environ.get("GIT_CONFIG_COUNT", "")
    n = int(count) if count.isdigit() else 0
    owner = os.environ.get("GIT_CONFIG_PARAMETERS", "")
    return {
        "GIT_CONFIG_COUNT": str(n + 1),
        f"GIT_CONFIG_KEY_{n}": "commit.gpgsign",
        f"GIT_CONFIG_VALUE_{n}": "false",
        "GIT_CONFIG_PARAMETERS": f"{owner} 'commit.gpgsign=false'".lstrip(),
    }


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
        env.update(FOREGROUND)
        # the worktree's own venv, never the owner's (#116)
        env = {k: v for k, v in {**env, **agent_env(wt)}.items() if v is not None}
        # its output goes to files, not pipes: a server the run leaves behind would hold a
        # pipe open, and the wait for the run's end would never end
        out, err = tmp / f".{kind}-{stamp}.out", tmp / f".{kind}-{stamp}.err"
        now = tmp / f".{kind}-{stamp}.now"
        env[NOW] = str(now)
        with self.of.lock, open(out, "w+") as fo, open(err, "w+") as fe:
            if self.of.stopping():  # with the check, so Ctrl+C sees every agent that starts
                raise Stopped
            # its own process group: Ctrl+C reaches only the script, which stops the whole group
            started = time.monotonic()
            p = subprocess.Popen(  # noqa: S603
                cmd.argv, cwd=wt, stdout=fo, stderr=fe, text=True, start_new_session=True, env=env
            )
            self.agents[p.pid] = Agent(n, kind, process.clock(), p, now)
        # Ctrl+C here (the review runs on the main thread) leaves it in self.agents, so
        # stopped_by_you stops it
        late = False
        try:
            p.wait(AGENT_TIME_LIMIT)
        except subprocess.TimeoutExpired:
            late = True
            stop_agent(p)
        wall_ms = round((time.monotonic() - started) * 1000)
        stdout, stderr = (f.read_text(errors="replace") for f in (out, err))
        for f in (out, err):
            f.unlink()
        now.unlink(missing_ok=True)
        with self.of.lock:
            self.agents.pop(p.pid, None)
        # what the run left running: anything with its mark, then its process group (#109)
        left = stop_marked(mark)
        stop_agent(p)
        if left:
            self.say.note(f"{whose(n, kind)} run left {left} process(es) running: stopped them")
        if self.of.stopping():
            raise Stopped
        return Ran(stdout, stderr, p.returncode, wall_ms, late)
