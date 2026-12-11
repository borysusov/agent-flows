"""GitHub down: a while GitHub doesn't answer is waited out with growing pauses (#447)."""

import collections
import contextlib
import json
import threading
import urllib.request

from .. import process
from ..core import OUTAGE_LIMIT, OUTAGE_OWN, OUTAGE_PAUSES
from ..stops import GitHubDown, GitHubError, NetworkError
from ..text import clip

STATUS_URL = "https://www.githubstatus.com/api/v2/status.json"

READ, WRITE = "read", "write"  # the two kinds of gh call an outage can hit apart (#454)
# the two APIs gh calls: REST (`gh api <path>`) often answers while GraphQL (every other gh
# command) is down, so a call's class is its kind and its API (#468)
REST, GRAPHQL = "rest", "graphql"


def api_of(args):
    """The API gh `args` go to: REST for `gh api <path>`, else GraphQL."""
    return REST if args[:1] == ("api",) and args[1:2] != ("graphql",) else GRAPHQL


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

    def __init__(self, kind, api=GRAPHQL):
        self.kind = kind  # READ or WRITE (#454)
        self.cls = (kind, api)  # only a call of its class (kind and API) ends its outage
        self.since = None  # process.clock() when this call first found GitHub down
        self.pauses = 0  # pauses this call took: the next one is longer
        # a call of its class went through meanwhile: this call's own trouble, no outage;
        # it holds no ticket back, and fails as its own error after OUTAGE_OWN (#468)
        self.answered = False


class Outage:
    """GitHub not answering, as every gh call of a night sees it, by class (READ or WRITE: an
    outage may hit writes only, #454): whether a call waits now, so the queue starts no new
    ticket meanwhile, one `log` note per outage, and whether a call of a class already waited
    out the whole OUTAGE_LIMIT. Each call keeps its own clock (a Wait). Once `stopping()`
    (Ctrl+C), no call waits (#481)."""

    def __init__(self, log, stopping):
        self.log, self.stopping = log, stopping
        self.waits = set()  # the Waits of the calls waiting for GitHub now
        self.noted = set()  # the classes whose outage has its note in the log
        self.given_up = set()  # classes a call waited OUTAGE_LIMIT for: their calls fail at once
        self.spent = collections.Counter()  # thread id -> seconds its calls waited for GitHub
        # while a budget holds (#463): [seconds of outage waits left, its seconds], else None
        self.budget = None
        self.lock = threading.Lock()

    @contextlib.contextmanager
    def waits_at_most(self, seconds):
        """For its duration, the calls' waits for GitHub add up to `seconds` at most, all
        calls together: one shared budget of time waited (not time passed), so a pass of
        several tickets can't wait out an hour each (#463). A call it cuts short marks no
        class given up, so nothing of it outlives the budget."""
        self.budget = [seconds, seconds]
        try:
            yield
        finally:
            self.budget = None

    def down(self):
        """Whether a call waits for GitHub now: no new ticket starts. Once a wait ran out
        (OUTAGE_LIMIT), a failing call of its class fails at once until one of that class goes
        through, and tickets start again. A call whose class goes through meanwhile holds
        no ticket back (#468)."""
        with self.lock:
            return any(not w.answered for w in self.waits)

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

    def answered(self, cls):
        """A gh call of class `cls` (a Wait's) went through: GitHub is back for that class,
        so a call of it still waiting has trouble of its own. Its next outage gets its own
        note once no call of it waits any more."""
        with self.lock:
            self.given_up.discard(cls)
            waiting = [w for w in self.waits if w.cls == cls]
            for w in waiting:
                w.answered = True
            if not waiting:
                self.noted.discard(cls)

    def wait_out(self, wait, err, probe=None):
        """GitHub failed a call (its Wait `wait`) with `err`: pause OUTAGE_PAUSES, growing over
        this call's outage, then the last one again. Return after one pause for the call to
        try again, or with a `probe()` (a cheap read) as soon as it says GitHub answers. Raise
        a GitHubDown, which stops only the call's ticket, once this call has waited
        OUTAGE_LIMIT seconds, or at once when another call of its class already did and none
        went through since, or when the night is stopping. Raise a GitHubError, the call's
        own, once it waited OUTAGE_OWN while calls of its class went through (#468)."""
        with self.lock:
            if self.stopping():
                raise not_waited(err)
            if wait.cls in self.given_up:
                raise gave_up(err)
            if wait.answered and process.clock() - wait.since >= OUTAGE_OWN:
                raise its_own(err)
            note = wait.since is None and not self.noted  # one per outage, never per retry
            if wait.since is None:
                wait.since = process.clock()
            self.noted.add(wait.cls)
            self.waits.add(wait)
        try:
            if note:
                self.note(err)
            self.paused(wait, probe)
        except NetworkError:
            if self.stopping():
                raise not_waited(err) from None
            budget = self.budget
            if budget is not None and budget[0] <= 0:  # the budget ran out, not the hour
                raise GitHubDown(
                    f"GitHub didn't answer within its {budget[1] // 60} min budget: {clip(err)}"
                ) from None
            with self.lock:
                self.given_up.add(wait.cls)
            raise gave_up(err) from None
        finally:
            with self.lock:
                self.waits.discard(wait)

    def note(self, err):
        """The night.log note an outage gets once, with githubstatus.com's word on it."""
        status = status_page() or "can't be read"
        self.log(
            f"GitHub isn't answering ({clip(err, 120)}): waiting up to "
            f"{OUTAGE_LIMIT // 3600} h, no new ticket starts meanwhile; "
            f"githubstatus.com: {status}"
        )

    def left(self):
        """Seconds of waiting left in the budget that holds now (waits_at_most()), or
        OUTAGE_LIMIT."""
        budget = self.budget
        return OUTAGE_LIMIT if budget is None else budget[0]

    def spend(self, seconds):
        """`seconds` of an outage wait: taken from the budget that holds now, if any."""
        with self.lock:
            if self.budget is not None:
                self.budget[0] -= seconds

    def paused(self, wait, probe):
        """wait_out()'s pauses for one call: return after one, or once `probe()` answers;
        raise a NetworkError once its `wait` reached OUTAGE_LIMIT, the budget is spent or the
        night is stopping."""
        while True:
            waited, left = process.clock() - wait.since, self.left()
            if waited >= OUTAGE_LIMIT or left <= 0 or self.stopping():
                raise NetworkError
            seconds = OUTAGE_PAUSES[min(wait.pauses, len(OUTAGE_PAUSES) - 1)]
            wait.pauses += 1
            ends = OUTAGE_OWN if wait.answered and waited < OUTAGE_OWN else OUTAGE_LIMIT
            seconds = min(seconds, ends - waited, left)
            self.spend(seconds)
            self.pause(seconds)
            if probe is None or probe():
                return


def not_waited(err):
    """The error of a call GitHub failed while the night stops (Ctrl+C): no wait (#481)."""
    return NetworkError(f"GitHub isn't answering and the night is stopping: {clip(err)}")


def its_own(err):
    """The error of a call that kept failing while GitHub answered others: no outage (#468)."""
    return GitHubError(
        f"{clip(err)} (for {OUTAGE_OWN // 60} min, while GitHub answers other calls like it)"
    )


def gave_up(err):
    """The error of a call GitHub didn't answer for OUTAGE_LIMIT: it stops its ticket."""
    return GitHubDown(f"GitHub didn't answer for {OUTAGE_LIMIT // 3600} h: {clip(err)}")
