"""GitHub down: a while GitHub doesn't answer is waited out with growing pauses (#447)."""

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


class Outage:
    """GitHub not answering, as every gh call of a night sees it: since when, so the queue
    starts no new ticket meanwhile, and the wait each failed call takes. One `log` note per
    outage."""

    def __init__(self, log):
        self.log = log
        self.since = None  # process.now() when GitHub stopped answering; None while it answers
        self.waits = 0  # pauses taken in this outage, by every call: the next one is longer
        self.waiting = 0  # calls waiting for GitHub now
        self.lock = threading.Lock()

    def down(self):
        """Whether a call waits for GitHub now: no new ticket starts. Once a wait ran out
        (OUTAGE_LIMIT), a call fails at once until one goes through, and tickets start again."""
        return self.waiting > 0

    def answered(self):
        """A gh call went through: GitHub is back."""
        with self.lock:
            self.since, self.waits = None, 0

    def wait_out(self, err, probe):
        """GitHub failed a call with `err`: pause OUTAGE_PAUSES, growing over the outage, then
        the last one again, and return as soon as `probe()` (a cheap call) says GitHub answers,
        for the call to try again. Raise a NetworkError, which stops only the call's ticket,
        once GitHub has been down for OUTAGE_LIMIT seconds."""
        with self.lock:
            first = self.since is None
            if first:
                self.since = process.now()
            since = self.since
            self.waiting += 1
        try:
            self.paused(err, since, first, probe)
        finally:
            with self.lock:
                self.waiting -= 1

    def paused(self, err, since, first, probe):
        """wait_out()'s pauses for one call, GitHub down `since`, its note if `first`."""
        if first:
            status = status_page() or "can't be read"
            self.log(
                f"GitHub isn't answering ({clip(err, 120)}): waiting up to "
                f"{OUTAGE_LIMIT // 3600} h, no new ticket starts meanwhile; "
                f"githubstatus.com: {status}"
            )
        while True:
            waited = (process.now() - since).total_seconds()
            if waited >= OUTAGE_LIMIT:
                break
            with self.lock:
                seconds = OUTAGE_PAUSES[min(self.waits, len(OUTAGE_PAUSES) - 1)]
                self.waits += 1
            process.pause(min(seconds, OUTAGE_LIMIT - waited))
            if probe():
                return
        raise NetworkError(f"GitHub didn't answer for {OUTAGE_LIMIT // 3600} h: {clip(err)}")
