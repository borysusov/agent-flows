"""The GitHub transport: every `gh` call, with its rate-limit waits, network retries and
GitHub-down waits."""

import contextlib
import datetime
import json
import typing

from .. import process
from ..core import LIMIT_WAITS, RATE_LIMITED, RETRY_AFTER, SECONDARY_WAIT, TRANSIENT
from ..kinds import StopKind
from ..process import failed, retrying
from ..stops import NetworkError, NightStop, Reason
from ..text import clip
from .landed import went_through, writes
from .outage import READ, REST, WRITE, Outage, Wait, api_of


class GitHubSeam(typing.Protocol):
    """What every GitHub adapter has, like a TypeScript interface: GitHub runs `gh`, and the
    tests' FakeGitHub answers in memory. test_github checks both match it."""

    def gh(self, *args, safe_to_repeat=True): ...

    def json(self, *args): ...

    def rate_limit(self): ...

    def try_gh(self, *args, safe_to_repeat=True): ...

    def down(self): ...

    def waits_at_most(self, seconds): ...

    def waited(self): ...


class GitHub:
    """GitHub through `gh`, for one caller.

    Each rate-limit wait or retry is one line to `log`. `too_late(at)` says why a wait until
    `at` would end the night (or None); `waiting(text)` shows a wait (a context manager). A
    night builds its own; outside a night, GitHub() prints. Tests use FakeGitHub in fake_github.py.
    """

    def __init__(self, log=None, too_late=None, waiting=None, stopping=None):
        self.log = log or (lambda msg: print(msg, flush=True))
        self.too_late = too_late or (lambda at: None)
        self.waiting = waiting or (lambda text: contextlib.nullcontext())
        self.stopping = stopping or (lambda: False)  # Ctrl+C: no call waits (#481)
        self.outage = Outage(self.log, self.stopping)  # GitHub not answering (#447)

    def gh(self, *args, safe_to_repeat=True):
        """Run gh and return its output.

        A rate limit is waited out for any command: GitHub refused it, so nothing happened.
        A network error or a 5xx gets GH_TRIES tries only when `safe_to_repeat`: a comment or
        a new PR that may have gone through is not sent twice. One that still fails is GitHub
        down: waited out (Outage, after_outage()). Raises like process.run (a NetworkError when
        the network is why, a GitHubDown when GitHub stayed down), or NightStop if the limit
        resets too late.
        """
        # its own wait for GitHub down, by its class: read or write, REST or GraphQL
        waits, wait = 0, Wait(WRITE if writes(args) else READ, api_of(args))
        what = " ".join(map(str, ("gh", *args[:2])))

        def attempt():
            return process.try_run("gh", *args)

        while True:
            r = retrying(attempt, what, self.log) if safe_to_repeat else attempt()
            if not r.returncode:
                self.outage.answered(wait.cls)
                return r.stdout.strip()
            err = (r.stderr or r.stdout).strip()
            if TRANSIENT.search(err):
                done = self.after_outage(args, wait, err, safe_to_repeat)
                if done is not None:
                    return done
                continue
            if not (RATE_LIMITED.search(err) and waits < LIMIT_WAITS):
                raise failed(("gh", *args), err)
            waits += 1
            self._wait_out(err)

    def after_outage(self, args, wait, err, safe_to_repeat):
        """GitHub didn't answer the call `args` (its Wait `wait`) with `err`: wait it out.
        A REST read goes on once `gh api rate_limit` (REST too) answers; any other call
        tries again after each pause (#454, #468). Before a write is sent again, a look at
        GitHub says whether it went through: return its output then, else None to send it. A
        write not safe to repeat with no way to look fails unsent after one wait."""
        check = went_through(self, args) if wait.kind == WRITE else None
        while True:
            probe = self.answers if wait.cls == (READ, REST) else None
            self.outage.wait_out(wait, err, probe)
            if check is None:
                if safe_to_repeat:
                    return None
                raise failed(("gh", *args), err)
            try:
                return check()
            except NetworkError:  # GitHub can't tell yet: wait again, unsent
                continue

    def _wait_out(self, err):
        """Wait until the rate limit named in `err` resets, or stop the night if that's too
        late: no ticket would get far before it resets."""
        seconds = limit_wait(err, self)
        until = process.now() + datetime.timedelta(seconds=seconds)
        late = self.too_late(until)
        if self.stopping():  # Ctrl+C: no wait (#481)
            raise NetworkError(f"GitHub rate limit and the night is stopping: {clip(err)}")
        if late:
            raise NightStop(
                Reason(StopKind.GITHUB, f"GitHub rate limit, resets at {until:%H:%M}{late}")
            )
        wait = f"GitHub rate limit, retrying at {until:%H:%M}"
        self.log(wait)
        with self.waiting(wait):
            self.outage.pause(seconds)

    def json(self, *args):
        """gh() with its output parsed as JSON; None for no output."""
        return json.loads(self.gh(*args) or "null")

    def rate_limit(self):
        """Read `gh api rate_limit` once; raise RuntimeError if it fails.

        No retry and no rate-limit wait: it runs inside one.
        """
        r = process.try_run("gh", "api", "rate_limit")
        if r.returncode:
            raise failed(("gh", "api", "rate_limit"), (r.stderr or r.stdout).strip())
        return json.loads(r.stdout or "null")

    def answers(self):
        """Whether GitHub answers a cheap call now (`gh api rate_limit`)."""
        try:
            self.rate_limit()
        except (RuntimeError, ValueError):
            return False
        return True

    def down(self):
        """Whether GitHub isn't answering now: the queue starts no new ticket (#447)."""
        return self.outage.down()

    def waits_at_most(self, seconds):
        """A context in which every call's wait for GitHub ends `seconds` from its start, all
        calls together: the second tries' one budget (#463)."""
        return self.outage.waits_at_most(seconds)

    def waited(self):
        """Seconds this thread's calls waited for GitHub to answer so far: the CI wait leaves
        them out of its timeout (#447)."""
        return self.outage.waited()

    def try_gh(self, *args, safe_to_repeat=True):
        """gh() that never raises: its output, or "" with the error logged."""
        try:
            return self.gh(*args, safe_to_repeat=safe_to_repeat)
        except RuntimeError as e:
            self.log(str(e))
            return ""


def limit_wait(err, github):
    """Seconds to wait out the rate limit named in the gh error `err`.

    Until it resets, plus 5. When `github` can't tell when it resets (a secondary limit), as
    long as `err` asks (Retry-After), at least SECONDARY_WAIT (#483).
    """
    at = github_reset(err, github)
    if at is None:
        asked = RETRY_AFTER.search(err)
        return max(SECONDARY_WAIT, int(asked.group(1)) if asked else 0)
    return max((at - process.now()).total_seconds(), 0) + 5


# a rate_limit answer github_reset can't read: a missing or odd field, or a reset that
# fromtimestamp can't place (OverflowError, OSError)
_UNREADABLE = (
    RuntimeError,
    LookupError,
    AttributeError,
    TypeError,
    ValueError,
    OverflowError,
    OSError,
)


def github_reset(err, github):
    """When the rate limit named in `err` resets (local time), asked of `github`.

    None for a secondary limit, which has no reset, and for an answer it can't read.
    `gh api rate_limit` does not count against the limit.
    """
    key = "graphql" if "graphql" in err.lower() else "core"
    try:
        res = github.rate_limit()["resources"]
        spent = {k: v["reset"] for k, v in res.items() if v.get("remaining") == 0}
        reset = spent.get(key) or max(spent.values(), default=None)
        return datetime.datetime.fromtimestamp(reset) if reset else None
    except _UNREADABLE:
        return None
