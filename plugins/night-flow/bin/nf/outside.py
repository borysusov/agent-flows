"""The one gateway to the world outside night-flow: every gh, git and claude call, under the one
failure rule."""

import contextlib
import json
import os
import re
import signal
import subprocess
import tempfile
import time

from .own_git import own

PAUSES = (30, 60, 120, 300) + (600,) * 5  # seconds between tries: about an hour in all
RESET_WAIT = 5 * 60 * 60  # the longest wait for a reset time a service states
MARGIN = 60  # seconds after a stated reset before the next try
LIMIT = 10 * 60  # seconds a gh or git call may take before it fails
LIMITS = {"claude": 3 * 60 * 60, "sh": 30 * 60}  # an agent run's and a setup's, longer
# a reset time claude states, as an epoch: rate_limit_info's resetsAt, or "limit reached|<epoch>"
RESETS_AT = re.compile(r'(?:"resetsAt"\s*:\s*|limit reached\|)(\d+)')
TEXT = {"encoding": "utf-8", "errors": "replace"}  # how a call's bytes become text


class Stop(Exception):
    """A ticket, or the night, ends before it is done; `words` say why, in the failing call's
    own words where a call failed."""

    def __init__(self, words):
        super().__init__(words)
        self.words = words


def run_process(cmd, cwd=None, input=None, env=None, limit=None):
    """The real adapter: run `cmd` in its own process group, its output in files (a server it
    leaves behind would hold a pipe open), for at most `limit` seconds, then stop what is left
    of the group, also on Ctrl+C. Return (exit code, stdout, stderr), any byte that isn't
    UTF-8 as U+FFFD: this is where what the outside prints becomes text."""
    with tempfile.TemporaryFile("w+", **TEXT) as out, tempfile.TemporaryFile("w+", **TEXT) as err:
        try:
            p = subprocess.Popen(  # noqa: S603
                cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                **TEXT,
                start_new_session=True,
            )
        except OSError as e:  # no such program
            return 127, "", str(e)
        hung = False
        try:
            p.communicate(input, timeout=limit)
        except subprocess.TimeoutExpired:
            hung = True
        finally:
            with contextlib.suppress(OSError):  # the group is gone already
                os.killpg(p.pid, signal.SIGKILL if p.poll() is None else signal.SIGTERM)
            p.wait()
        out.seek(0)
        err.seek(0)
        if hung:
            return (
                124,
                out.read(),
                f"{err.read()}\nnight-flow stopped it: no answer in {limit} seconds",
            )
        return p.returncode, out.read(), err.read()


def words_of(err, out, lines=10):
    """A failed call's own words: the last `lines` of what it printed on stderr, else stdout."""
    text = (err or "").strip() or (out or "").strip()
    return "\n".join(text.splitlines()[-lines:])


class Outside:
    """call() runs one gh, git or claude command through `run` (run_process, or the tests'
    fake) and gives its stdout. `now` (epoch seconds) and `sleep` are the clock the night's
    waits run on; `waiting(words, seconds)` is told of each wait before a retry."""

    def __init__(self, run=run_process, now=time.time, sleep=time.sleep):
        self.run, self.now, self.sleep = run, now, sleep
        self.waiting = lambda words, seconds: None

    def call(self, tool, args, *, check=False, look=None, **how):
        """Run `tool` with `args` (`how`: its cwd, input and env), git free of the owner's setup
        (own_git); return its stdout. A failure is tried again after each of PAUSES, then
        raises Stop with the call's own words. `check`: True when a failure is the call's
        answer (a conflict, a refusal), or a function of its stdout that says so: it raises
        Stop at once. `look`, for a write: after a failure, before it is sent again, a function
        that gives what the call would have, or None when it didn't land."""
        cmd = [tool, *map(str, args)]
        if tool == "git":
            cmd, how = own(self.once, cmd[1:], how)
        for pause in PAUSES:
            code, out, err = self.once(cmd, how)
            if not code:
                return out
            if check is True or (check and check(out)):
                raise Stop(words_of(err, out))
            self.wait(tool, words_of(err, out), pause, out + err)
            landed = look() if look else None
            if landed is not None:
                return landed
        code, out, err = self.once(cmd, how)
        if code:
            raise Stop(words_of(err, out))
        return out

    def once(self, cmd, how):
        return self.run(cmd, **how, limit=LIMITS.get(cmd[0], LIMIT))

    def wait(self, tool, words, pause, said):
        """Wait `pause` before the next try, or until the reset the service states if that is
        later; a reset beyond RESET_WAIT raises Stop with `words` at once."""
        reset = self.reset(tool, said)
        until = reset - self.now() if reset is not None else 0
        if until > RESET_WAIT:
            raise Stop(words)
        seconds = max(pause, until + MARGIN) if until > 0 else pause
        self.waiting(words, seconds)
        self.sleep(seconds)

    def reset(self, tool, said):
        """When the limit that refused a call resets (epoch seconds), if the service states it:
        claude in its output, GitHub in `gh api rate_limit` (a limit used up). Else None."""
        if tool == "claude":
            found = RESETS_AT.search(said)
            return int(found.group(1)) if found else None
        if tool != "gh":
            return None
        code, out, _ = self.run(["gh", "api", "rate_limit"], limit=LIMIT)
        try:
            limits = json.loads(out)["resources"].values() if not code else []
            return max((r["reset"] for r in limits if r.get("remaining") == 0), default=None)
        except (ValueError, KeyError, TypeError, AttributeError):  # an answer it can't read
            return None
