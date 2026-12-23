"""The one gateway to the world outside night-flow: every call of gh, git and claude, under the
one failure rule."""

import contextlib
import json
import os
import re
import signal
import subprocess
import tempfile
import time
import uuid

from . import leftovers
from .own_git import own

HUNG = 124  # the exit code of a call stopped at its time limit, as timeout(1) gives it
PAUSES = (30, 60, 120, 300) + (600,) * 5  # seconds between tries: about an hour in all
RESET_WAIT = 5 * 60 * 60  # the longest wait for a reset time a service states
MARGIN = 60  # seconds after a stated reset before the next try
LIMIT = 10 * 60  # seconds a gh or git call may take before it fails
LIMITS = {"claude": 3 * 60 * 60, "sh": 30 * 60}  # an agent run's and a setup's, longer
# a reset time claude states, as an epoch: rate_limit_info's resetsAt, or "limit reached|<epoch>"
RESETS_AT = re.compile(r'(?:"resetsAt"\s*:\s*|limit reached\|)(\d+)')
# the HTTP statuses of a refusal that may pass, as the Claude API's own clients retry them: these
# and every 5xx; any other 4xx (signed out, no credit, a bad request) stands until someone acts
PASSING = (408, 409, 429)
NO_LOGIN = 4  # gh's exit code when it has no login to use (`gh help exit-codes`)
A_NUMBER = re.compile(r"\S*\d\S*")  # a word with a digit in it: an id, a sha, a link, a count
TEXT = {"encoding": "utf-8", "errors": "replace"}  # how a call's bytes become text


class Stop(Exception):
    """A ticket, or the night, ends before it is done; `words` say why, in the failing call's
    own words where a call failed. Two stops are the same when `same` is: the words, for a failed
    call without the parts that change per call (`call_stop`)."""

    def __init__(self, words, same=""):
        super().__init__(words)
        self.words, self.same = words, same or words


class TimedOut(Stop):
    """A call of a tool with a longer limit of its own (LIMITS) hit it: hours went, and it may
    have left half its work, so whoever made it decides whether it runs again."""


def call_stop(words, kind=Stop):
    """The Stop (of `kind`) of a failed call that said `words`: the same as another's that differ
    only in their A_NUMBER words, such as a request id or the ticket's number in a link."""
    return kind(words, " ".join(A_NUMBER.sub("", words).split()))


def end(p, mark):
    """Stop what is left of the call `p`: its process group; for an agent run, whose `mark` isn't
    "", after claude had GRACE to stop the commands it runs, and with what it left running."""
    try:
        if mark and p.poll() is None:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(leftovers.GRACE)
    finally:  # a second Ctrl+C too
        with contextlib.suppress(OSError):  # the group is gone already
            os.killpg(p.pid, signal.SIGKILL if p.poll() is None else signal.SIGTERM)
        p.wait()
        if mark:
            leftovers.stop(mark)


def run_process(cmd, cwd=None, input=None, env=None, limit=None):
    """The real adapter: run `cmd` in its own process group, its output in files (a server it
    leaves behind would hold a pipe open), for at most `limit` seconds, then stop what is left
    of the group, also on Ctrl+C, and what an agent run (claude) started outside it (leftovers).
    Return (exit code, stdout, stderr), any byte that isn't UTF-8 as U+FFFD: this is where what
    the outside prints becomes text."""
    mark = uuid.uuid4().hex if cmd[0] == "claude" else ""
    if mark:
        env = {**(os.environ if env is None else env), leftovers.MARK: mark}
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
            end(p, mark)
        out.seek(0)
        err.seek(0)
        if hung:
            return (
                HUNG,
                out.read(),
                f"{err.read()}\nnight-flow stopped it: no answer in {limit} seconds",
            )
        return p.returncode, out.read(), err.read()


def fields(out):
    """The JSON object a call printed, or {} when it printed anything else."""
    try:
        data = json.loads(out)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def message(data):
    """What claude's answer `data` says to a person: its result and errors, without the ids, times
    and counts around them; "" when it says nothing."""
    said = [data.get("result"), *(data.get("errors") or [])]
    return "\n".join(x.strip() for x in said if isinstance(x, str) and x.strip())


def words_of(err, out, lines=10):
    """A failed call's own words: claude's message, else the last `lines` of what it printed on
    stderr, else stdout."""
    text = message(fields(out)) or (err or "").strip() or (out or "").strip()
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
        raises Stop with the call's own words; one that stands (stands()) raises it at once,
        and a run of hours that hit its limit raises TimedOut.
        `check`: True when a failure is the call's answer (a conflict, a refusal), or a function
        of its stdout that says so: it raises Stop at once too. `look`, for a write: after a
        failure, before it is sent again, a function that gives what the call would have, or
        None when it didn't land."""
        cmd = [tool, *map(str, args)]
        if tool == "git":
            cmd, how = own(self.once, cmd[1:], how)
        for pause in (*PAUSES, None):
            code, out, err = self.once(cmd, how)
            if not code:
                return out
            if code == HUNG and tool in LIMITS:
                raise call_stop(words_of(err, out), TimedOut)
            if pause is None or check is True or (check and check(out)):
                raise call_stop(words_of(err, out))
            self.wait(tool, (code, out, err), pause)
            landed = look() if look else None
            if landed is not None:
                return landed

    def once(self, cmd, how):
        return self.run(cmd, **how, limit=LIMITS.get(cmd[0], LIMIT))

    def wait(self, tool, failed, pause):
        """Wait `pause` before the next try of a call that `failed` (its exit code, stdout and
        stderr), or until the reset the service states if that is later. A reset beyond
        RESET_WAIT, or a failure with no reset that stands, raises Stop at once."""
        code, out, err = failed
        words = words_of(err, out)
        # what the service says of the failure besides its words
        told = self.asked(["gh", "api", "rate_limit"]) if tool == "gh" else fields(out)
        reset = self.reset(tool, out + err, told)
        until = reset - self.now() if reset is not None else 0
        if until > RESET_WAIT or (reset is None and self.stands(tool, code, told)):
            raise call_stop(words)
        seconds = max(pause, until + MARGIN) if until > 0 else pause
        self.waiting(words, seconds)
        self.sleep(seconds)

    def asked(self, cmd):
        """The JSON object `cmd` prints, also on a failure, or {}."""
        return fields(self.run(cmd, limit=LIMIT)[1])

    def stands(self, tool, code, told):
        """Whether waiting can't fix the failure of `tool` with exit `code`, from the facts the
        tools give: the HTTP status in claude's answer `told`, or claude signed out; gh with no
        login, or GitHub refusing its token in `told`, its answer to `gh api rate_limit`."""
        if tool == "gh":
            return code == NO_LOGIN or told.get("status") == "401"
        if tool != "claude":
            return False
        status = told.get("api_error_status")
        if isinstance(status, int):
            return 400 <= status < 500 and status not in PASSING
        return self.signed_out()

    def signed_out(self):
        """Whether claude says it has no login: `claude auth status` exits 1 then, with JSON."""
        return self.asked(["claude", "auth", "status"]).get("loggedIn") is False

    def reset(self, tool, said, told):
        """When the limit that refused a call resets (epoch seconds), if the service states it:
        claude in what it `said`, GitHub in its rate limits `told` (a limit used up). Else
        None."""
        if tool == "claude":
            found = RESETS_AT.search(said)
            return int(found.group(1)) if found else None
        if tool != "gh":
            return None
        try:
            limits = told["resources"].values()
            return max((r["reset"] for r in limits if r.get("remaining") == 0), default=None)
        except (KeyError, TypeError, AttributeError):  # an answer it can't read
            return None
