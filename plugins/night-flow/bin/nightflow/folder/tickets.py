"""Each ticket's record in results.json: one owner for its status, by transitions."""

import json
import threading

from ..core import NIGHT
from ..kinds import StopKind
from ..stops import Reason
from .night_folder import write_json

BY_YOU = "stopped by you"  # the reason Ctrl+C gives each ticket in flight
CLOSED = "stopped: the terminal closed"  # a hang-up's (SIGHUP, #499), as night.log says (#504)
# the stops from the night's terminal: Ctrl+C or a hang-up; `--resume` runs the ticket again
TERMINAL_STOPS = (BY_YOU, CLOSED)


STATUS_FIELDS = {"status", "reason", "kind"}  # set only by a Tickets transition


class Tickets:
    """Each ticket's status in one night, and the night's own entry (NIGHT): the dict
    results.json holds, written whole after every change (`path` None: in memory only), under
    the night's `lock`. Transitions: start, merged, stopped, stopped_by_you, forget. The first
    final status wins: a later stop or merge changes nothing and returns False, so the caller
    comments, labels or closes only when its transition happened. Plain fields go through
    note(), which refuses the status fields."""

    def __init__(self, data=None, path=None, lock=None):
        self.data = {} if data is None else data
        self.path, self.lock = path, lock or threading.Lock()

    @classmethod
    def read(cls, path, lock=None):
        """A night's results.json."""
        return cls(json.loads(path.read_text()) if path.exists() else {}, path, lock)

    def _save(self):
        if self.path is not None:
            write_json(self.path, self.data)

    def _move(self, n, allowed, **fields):
        """Set `fields` on ticket `n` if allowed(its entry), and save; return whether it did. A
        ticket that runs again makes the night's end chores due again (#504)."""
        with self.lock:
            entry = self.data.get(str(n), {})
            if not allowed(entry):
                return False
            self.data.setdefault(str(n), {}).update(fields)
            if fields.get("status") == "running":
                self.data.get(NIGHT, {}).pop("endDone", None)
            self._save()
            return True

    # -- transitions
    def start(self, n, **fields):
        """A ticket starts: recorded before anything on GitHub, so a crash leaves a trace."""
        return self._move(
            n, lambda e: not final(e), status="running", reason=None, kind=None, **fields
        )

    def merged(self, n, cut_off=False):
        """Its PR merged. `cut_off`: seen by a resumed night, after Ctrl+C stopped it."""
        return self._move(
            n,
            lambda e: not final(e) or (cut_off and e.get("reason") in TERMINAL_STOPS),
            status="merged",
            reason=None,
            kind=None,
        )

    def stopped(self, n, reason):
        """It stops with `reason` (a Reason: its kind goes beside it)."""
        return self._move(
            n, lambda e: not final(e), status="stopped", reason=reason, kind=reason.kind
        )

    def again(self, n):
        """A ticket stopped for an outside reason runs again, its record kept (#447)."""
        return self._move(
            n,
            lambda e: e.get("status") == "stopped" and e.get("reason") not in TERMINAL_STOPS,
            status="running",
            reason=None,
            kind=None,
        )

    def stopped_by_you(self, n, reason=BY_YOU):
        """The night's terminal stopped it in flight: Ctrl+C (BY_YOU), or a hang-up (CLOSED)."""
        return self._move(n, lambda e: not final(e), status="stopped", reason=reason, kind=None)

    def forget(self, n):
        """A cut-off ticket goes back to the queue: its entry is dropped."""
        with self.lock:
            self.data.pop(str(n), None)
            self._save()

    # -- plain fields
    def note(self, n, **fields):
        """Plain fields of ticket `n` (its PR, tests, review...), never its status."""
        if STATUS_FIELDS & set(fields):
            raise ValueError(f"note() can't set {sorted(STATUS_FIELDS & set(fields))}")
        with self.lock:
            self.data.setdefault(str(n), {}).update(fields)
            self._save()

    def note_night(self, **fields):
        with self.lock:
            self.data.setdefault(NIGHT, {}).update(fields)
            self._save()

    def stop_night(self, reason):
        """A night stop (a Reason): one {text, kind} entry in the night's list (#449)."""
        with self.lock:
            night = self.data.setdefault(NIGHT, {})
            night.setdefault("stops", []).append({"text": str(reason), "kind": reason.kind})
            self._save()

    def end_done(self, chore):
        """One of the night's end chores (`chore`, its name) finished: a resumed night runs it
        no more (#504)."""
        with self.lock:
            done = self.data.setdefault(NIGHT, {}).setdefault("endDone", [])
            if chore not in done:
                done.append(chore)
                self._save()

    # -- queries: the night's own entry is never a ticket
    @property
    def night(self):
        return self.data.get(NIGHT, {})

    def ended(self, chore):
        """Whether the end chore named `chore` finished, in this start or an earlier one."""
        return chore in self.night.get("endDone", [])

    def items(self):
        """(number as text, entry) of each ticket, by number."""
        return sorted(
            ((k, v) for k, v in self.data.items() if k != NIGHT), key=lambda kv: int(kv[0])
        )

    def get(self, n):
        return self.data.get(str(n), {})

    def numbers(self, status):
        return [k for k, v in self.items() if v.get("status") == status]

    def stopped_items(self):
        """(number, entry) of each stopped ticket, oldest number first."""
        return [(k, r) for k, r in self.items() if r.get("status") == "stopped"]

    def cut_off(self):
        """Tickets an earlier start of this night left in flight: still running, or stopped by
        Ctrl+C or a hang-up. A stop for any other reason (a crash too) stays, for a person to
        look at."""
        return [
            (k, v)
            for k, v in self.items()
            if v.get("status") == "running" or v.get("reason") in TERMINAL_STOPS
        ]

    def any_stop(self):
        """A ticket stopped, or the night did, in this start or an earlier one."""
        return bool(self.night.get("stops")) or bool(self.numbers("stopped"))


def night_stop_reasons(night):
    """The stops in a night's entry of results.json (`night`), each a Reason. An older night
    wrote each stop as plain text, its kind in a map keyed by that text (#449)."""
    kinds = night.get("kinds", {})
    return [
        _reason(s.get("kind"), s.get("text", ""))
        if isinstance(s, dict)
        else _reason(kinds.get(s), s)
        for s in night.get("stops", [])
    ]


def _reason(kind, text):
    """A stop read back: a kind this version doesn't know files under the catch-all."""
    known = kind in {k.value for k in StopKind}
    return Reason(StopKind(kind) if known else StopKind.STOP, text)


def final(entry):
    return entry.get("status") in ("merged", "stopped")
