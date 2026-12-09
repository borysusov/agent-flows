"""What a night says: each line timed into night.log, then shown on the terminal or the board."""

import datetime
import re

from ..folder.night_log import NightLog, append
from ..kinds import StopKind


class Say:
    """A night's lines: each one timed into night.log (its folder) under the night's `lock`, and
    onto the terminal through its view unless the live board shows it. `events` writes the
    lines the report reads back, through log() (a test's own log() sees them too)."""

    def __init__(self, view, folder, lock):
        self.view, self.folder, self.lock = view, folder, lock
        self.events = NightLog(lambda msg, kind=None: self.log(msg, kind=kind))

    def log(self, msg, terminal=True, kind=None):
        """A timed line to night.log, and to the terminal unless the live view shows it. A
        notable event's `kind` (a StopKind) goes in night.log after the time, as "[ci]"."""
        if kind is not None and not isinstance(kind, StopKind):  # a plain string could be a typo
            raise TypeError(f"a line's kind is a StopKind, not {kind!r}")
        at = f"{datetime.datetime.now():%H:%M:%S}"
        if terminal:
            self.view.print(f"{at} {msg}")
        with self.lock:
            append(self.folder.log, at, msg, kind)

    def note(self, line, warn=False, kind=None):
        """A log line that also shows on the board under this thread's ticket (#103), without
        its leading "#<n> "; `warn` marks it yellow, and keeps it on a merged ticket."""
        self.log(line, kind=kind)
        self.view.note(self.view.key(), re.sub(r"^#\d+ ", "", line), warn)

    def warn(self, line, terminal=True, kind=None):
        """A log line about the whole night that also shows under the board's header."""
        self.log(line, terminal, kind=kind)
        self.view.warn(re.sub(r"^WARNING: ", "", line))
