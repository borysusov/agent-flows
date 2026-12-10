"""GitHub down: a while GitHub doesn't answer is waited out with growing pauses (#447)."""

import collections
import json
import threading
import urllib.request

from .. import process
from ..core import OUTAGE_LIMIT, OUTAGE_PAUSES
from ..stops import NetworkError
from ..text import clip

STATUS_URL = "https://www.githubstatus.com/api/v2/status.json"


def status_page():
    """githubstatus.com's word on GitHub now, e.g. "minor (Partial System Outage)", or None
    when it can't be read. Tests replace it."""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=10) as r:
            s = json.load(r)["status"]
        return f"{s['indicator']} ({s['description']})"
    except (OSError, ValueError, LookupError, TypeError):
        return None


class Wait:
    """One gh call's wait for GitHub: its own clock and its own growing pauses, so another
    call that goes through meanwhile neither resets nor speeds them up."""

    def __init__(self):
        self.since = None  # process.now() when this call first found GitHub down
        self.pauses = 0  # pauses this call took: the next one is longer


class Outage:
    """GitHub not answering, as every gh call of a night sees it: whether a call waits now, so
    the queue starts no new ticket meanwhile, one `log` note per outage, and whether a call
    already waited out the whole OUTAGE_LIMIT. Each call keeps its own clock (a Wait)."""

    def __init__(self, log):
        self.log = log
        self.waiting = 0  # calls waiting for GitHub now
        self.noted = False  # this outage's note is in the log
        self.given_up = False  # a call waited OUTAGE_LIMIT: a failing call fails at once
        self.spent = collections.Counter()  # thread id -> seconds its calls waited for GitHub
        self.lock = threading.Lock()

    def down(self):
        """Whether a call waits for GitHub now: no new ticket starts. Once a wait ran out
        (OUTAGE_LIMIT), a failing call fails at once until one goes through, and tickets
        start again."""
        return self.waiting > 0

    def pause(self, seconds):
        """Wait `seconds` for GitHub, counted for this thread (waited())."""
        with self.lock:
            self.spent[threading.get_ident()] += seconds
        process.pause(seconds)

    def waited(self):
        """Seconds this thread's gh calls waited for GitHub to answer so far: an outage or a
        rate limit. The CI wait leaves them out of its timeout."""
        with self.lock:
            return self.spent[threading.get_ident()]

    def answered(self):
        """A gh call went through: GitHub is back. The next outage gets its own note once no
        call waits any more."""
        with self.lock:
            self.given_up = False
            if not self.waiting:
                self.noted = False

    def wait_out(self, wait, err, probe):
        """GitHub failed a call (its Wait `wait`) with `err`: pause OUTAGE_PAUSES, growing over
        this call's outage, then the last one again, and return as soon as `probe()` (a cheap
        call) says GitHub answers, for the call to try again. Raise a NetworkError, which stops
        only the call's ticket, once this call has waited OUTAGE_LIMIT seconds, or at once when
        another call already did and none went through since."""
        with self.lock:
            if self.given_up:
                raise gave_up(err)
            note = wait.since is None and not self.noted  # once per outage, never per retry
            if wait.since is None:
                wait.since = process.now()
            self.noted = True
            self.waiting += 1
        try:
            if note:
                self.note(err)
            self.paused(wait, probe, self.pause)
        except NetworkError:
            with self.lock:
                self.given_up = True
            raise gave_up(err) from None
        finally:
            with self.lock:
                self.waiting -= 1

    def note(self, err):
        """The night.log note an outage gets once, with githubstatus.com's word on it."""
        status = status_page() or "can't be read"
        self.log(
            f"GitHub isn't answering ({clip(err, 120)}): waiting up to "
            f"{OUTAGE_LIMIT // 3600} h, no new ticket starts meanwhile; "
            f"githubstatus.com: {status}"
        )

    @staticmethod
    def paused(wait, probe, pause):
        """wait_out()'s pauses for one call, each by `pause(seconds)`: return once `probe()`
        answers; raise a NetworkError once its `wait` reached OUTAGE_LIMIT."""
        while True:
            waited = (process.now() - wait.since).total_seconds()
            if waited >= OUTAGE_LIMIT:
                raise NetworkError
            seconds = OUTAGE_PAUSES[min(wait.pauses, len(OUTAGE_PAUSES) - 1)]
            wait.pauses += 1
            pause(min(seconds, OUTAGE_LIMIT - waited))
            if probe():
                return


def gave_up(err):
    """The error of a call GitHub didn't answer for OUTAGE_LIMIT: it stops its ticket."""
    return NetworkError(f"GitHub didn't answer for {OUTAGE_LIMIT // 3600} h: {clip(err)}")
