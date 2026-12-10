"""GitHub down: a while GitHub doesn't answer is waited out with growing pauses (#447)."""

import collections
import json
import threading
import urllib.request

from .. import process
from ..core import OUTAGE_LIMIT, OUTAGE_PAUSES
from ..stops import GitHubDown, NetworkError
from ..text import clip

STATUS_URL = "https://www.githubstatus.com/api/v2/status.json"

READ, WRITE = "read", "write"  # the two classes of gh call an outage can hit apart (#454)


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
    """One gh call's wait for GitHub: its class (READ or WRITE), its own clock and its own
    growing pauses, so another call that goes through meanwhile neither resets nor speeds
    them up (#468)."""

    def __init__(self, kind):
        self.kind = kind  # READ or WRITE: only a call of its class ends its outage (#454)
        self.since = None  # process.now() when this call first found GitHub down
        self.pauses = 0  # pauses this call took: the next one is longer


class Outage:
    """GitHub not answering, as every gh call of a night sees it, by class (READ or WRITE: an
    outage may hit writes only, #454): whether a call waits now, so the queue starts no new
    ticket meanwhile, one `log` note per outage, and whether a call of a class already waited
    out the whole OUTAGE_LIMIT. Each call keeps its own clock (a Wait). Once `stopping()`
    (Ctrl+C), no call waits (#481)."""

    def __init__(self, log, stopping):
        self.log, self.stopping = log, stopping
        self.waiting = collections.Counter()  # class -> calls waiting for GitHub now
        self.noted = set()  # the classes whose outage has its note in the log
        self.given_up = set()  # classes a call waited OUTAGE_LIMIT for: their calls fail at once
        self.spent = collections.Counter()  # thread id -> seconds its calls waited for GitHub
        self.lock = threading.Lock()

    def down(self):
        """Whether a call waits for GitHub now: no new ticket starts. Once a wait ran out
        (OUTAGE_LIMIT), a failing call of its class fails at once until one of that class goes
        through, and tickets start again."""
        with self.lock:
            return sum(self.waiting.values()) > 0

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

    def answered(self, kind):
        """A gh call of class `kind` went through: GitHub is back for that class. Its next
        outage gets its own note once no call of it waits any more."""
        with self.lock:
            self.given_up.discard(kind)
            if not self.waiting[kind]:
                self.noted.discard(kind)

    def wait_out(self, wait, err, probe=None):
        """GitHub failed a call (its Wait `wait`) with `err`: pause OUTAGE_PAUSES, growing over
        this call's outage, then the last one again. Return after one pause for the call to
        try again, or with a `probe()` (a cheap read) as soon as it says GitHub answers. Raise
        a GitHubDown, which stops only the call's ticket, once this call has waited
        OUTAGE_LIMIT seconds, or at once when another call of its class already did and none
        went through since, or when the night is stopping."""
        with self.lock:
            if self.stopping():
                raise not_waited(err)
            if wait.kind in self.given_up:
                raise gave_up(err)
            note = wait.since is None and not self.noted  # one per outage, never per retry
            if wait.since is None:
                wait.since = process.now()
            self.noted.add(wait.kind)
            self.waiting[wait.kind] += 1
        try:
            if note:
                self.note(err)
            self.paused(wait, probe)
        except NetworkError:
            if self.stopping():
                raise not_waited(err) from None
            with self.lock:
                self.given_up.add(wait.kind)
            raise gave_up(err) from None
        finally:
            with self.lock:
                self.waiting[wait.kind] -= 1

    def note(self, err):
        """The night.log note an outage gets once, with githubstatus.com's word on it."""
        status = status_page() or "can't be read"
        self.log(
            f"GitHub isn't answering ({clip(err, 120)}): waiting up to "
            f"{OUTAGE_LIMIT // 3600} h, no new ticket starts meanwhile; "
            f"githubstatus.com: {status}"
        )

    def paused(self, wait, probe):
        """wait_out()'s pauses for one call: return after one, or once `probe()` answers;
        raise a NetworkError once its `wait` reached OUTAGE_LIMIT or the night is stopping."""
        while True:
            waited = (process.now() - wait.since).total_seconds()
            if waited >= OUTAGE_LIMIT or self.stopping():
                raise NetworkError
            seconds = OUTAGE_PAUSES[min(wait.pauses, len(OUTAGE_PAUSES) - 1)]
            wait.pauses += 1
            self.pause(min(seconds, OUTAGE_LIMIT - waited))
            if probe is None or probe():
                return


def not_waited(err):
    """The error of a call GitHub failed while the night stops (Ctrl+C): no wait (#481)."""
    return NetworkError(f"GitHub isn't answering and the night is stopping: {clip(err)}")


def gave_up(err):
    """The error of a call GitHub didn't answer for OUTAGE_LIMIT: it stops its ticket."""
    return GitHubDown(f"GitHub didn't answer for {OUTAGE_LIMIT // 3600} h: {clip(err)}")
