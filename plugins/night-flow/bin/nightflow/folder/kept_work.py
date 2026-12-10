"""Kept work (#448): the tickets whose work a night kept for a later one, in a file beside the
repo's nights, so cleaning a night's folder never loses it (#482)."""

import json

from .night_folder import write_json

__all__ = ["KeptWork"]


class KeptWork:
    """The kept work of a repo, {number: the ticket's record with its `kept`}, in the file at
    `path` (NightFolder.kept_work), read and written whole under `lock`."""

    def __init__(self, path, lock):
        self.path, self.lock = path, lock

    def all(self):
        """Every ticket's kept work: {number (a string): record}."""
        with self.lock:
            return self._read()

    def keep(self, n, record):
        """Ticket `n`'s work is kept, as its `record` says."""
        with self.lock:
            write_json(self.path, {**self._read(), str(n): record})

    def drop(self, n):
        """Ticket `n` has no kept work any more: it merged, or nothing usable was left."""
        with self.lock:
            found = self._read()
            if found.pop(str(n), None) is not None:
                write_json(self.path, found)

    def _read(self):
        try:
            found = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}
