"""The GitHub transport: every `gh` call, with its rate-limit waits, network retries and
GitHub-down waits."""

import contextlib
import datetime
import json
import typing

from .. import process
from ..core import LIMIT_WAITS, RATE_LIMITED, SECONDARY_WAIT, TRANSIENT
from ..kinds import StopKind
from ..process import failed, retrying
from ..stops import NightStop, Reason
from .outage import Outage, Wait


class GitHubSeam(typing.Protocol):
    """What every GitHub adapter has, like a TypeScript interface: GitHub runs `gh`, and the
    tests' FakeGitHub answers in memory. test_github checks both match it."""

    def gh(self, *args, safe_to_repeat=True): ...

    def json(self, *args): ...

    def rate_limit(self): ...

    def try_gh(self, *args, safe_to_repeat=True): ...

    def down(self): ...

    def waited(self): ...


class GitHub:
    """GitHub through `gh`, for one caller.

    Each rate-limit wait or retry is one line to `log`. `too_late(at)` says why a wait until
    `at` would end the night (or None); `waiting(text)` shows a wait (a context manager). A
    night builds its own; outside a night, GitHub() prints. Tests use FakeGitHub in fake_github.py.
    """

    def __init__(self, log=None, too_late=None, waiting=None):
        self.log = log or (lambda msg: print(msg, flush=True))
        self.too_late = too_late or (lambda at: None)
        self.waiting = waiting or (lambda text: contextlib.nullcontext())
        self.outage = Outage(self.log)  # GitHub not answering: waited out (#447)

    def gh(self, *args, safe_to_repeat=True):
        """Run gh and return its output.

        A rate limit is waited out for any command: GitHub refused it, so nothing happened.
        A network error or a 5xx gets GH_TRIES tries only when `safe_to_repeat`: a comment or
        a new PR that may have gone through is not sent twice. One that still fails is GitHub
        down: waited out (Outage), then tried again only when `safe_to_repeat` (#447). Raises
        like process.run (a NetworkError when the network is why, or GitHub stayed down), or
        NightStop if the limit resets too late.
        """
        waits, wait = 0, Wait()  # rate-limit waits; its own wait for GitHub down
        what = " ".join(map(str, ("gh", *args[:2])))

        def attempt():
            return process.try_run("gh", *args)

        while True:
            r = retrying(attempt, what, self.log) if safe_to_repeat else attempt()
            if not r.returncode:
                self.outage.answered()
                return r.stdout.strip()
            err = (r.stderr or r.stdout).strip()
            if TRANSIENT.search(err):
                self.outage.wait_out(wait, err, self.answers)
                if safe_to_repeat:
                    continue
                raise failed(("gh", *args), err)
            if not (RATE_LIMITED.search(err) and waits < LIMIT_WAITS):
                raise failed(("gh", *args), err)
            waits += 1
            self._wait_out(err)

    def _wait_out(self, err):
        """Wait until the rate limit named in `err` resets, or stop the night if that's too
        late: no ticket would get far before it resets."""
        seconds = limit_wait(err, self)
        until = process.now() + datetime.timedelta(seconds=seconds)
        late = self.too_late(until)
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

    Until it resets, plus 5. SECONDARY_WAIT when `github` can't tell when it resets.
    """
    at = github_reset(err, github)
    return SECONDARY_WAIT if at is None else max((at - process.now()).total_seconds(), 0) + 5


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
