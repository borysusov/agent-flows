"""A night's folder on disk: where each of its files is, its record files read and written whole."""

import collections
import contextlib
import json
import os
import tempfile
from pathlib import Path

from ..text import stopped_once, usd

# -- the paths ---------------------------------------------------------------------------
LOG = "night.log"  # night_log.py writes and reads it
RESULTS = "results.json"  # each ticket's record, and the night's own (Tickets)
SNAPSHOT = "snapshot.json"  # the queue as the night started
REVIEW = "review.md"  # the night review's text
FIX = "fix.json"  # the night fix: its findings, status and PR
FOLLOW_UPS = "follow-ups.json"  # what agents found outside their ticket
FAILING_NOTE = "already-failing.md"  # failures on the default branch; each worktree gets a copy
FAILING_CHECKS = "already-failing.json"  # their check names, recorded once when the night opens
REPORT = "report.md"
PAGE = "report.html"
MORNING = "morning.md"  # the morning's own notes, which /night-flow:morning writes
MORNING_RISK = "morning-risk.md"
IMAGES = "images"  # a ticket's evidence files, images/<n>/<file>
RUNS = "runs"  # one file per agent run: <ticket>-<kind>-<HHMMSS>.json
WORKTREES = "wt"  # one worktree per ticket, and the night review's
TMP = "tmp"  # one temp folder per ticket: TMPDIR of its agents

# the files the report page links as they are
RAW = (LOG, RESULTS, SNAPSHOT, REVIEW, FIX, FOLLOW_UPS)
# what a cleaned night keeps: the report, its page and the images it links, and the morning's
# notes and risk split
KEPT = (REPORT, PAGE, IMAGES, MORNING, MORNING_RISK)


# one agent run's file: its file `name`, ticket `key`, step `kind`, mtime `when`, `cost` and
# what claude -p printed (`data`)
Run = collections.namedtuple("Run", "name key kind when cost data")


def write_whole(path, text):
    """Write `text` all at once: to a temporary file of its own beside `path`, on disk, then
    renamed over it, so a write cut off half-way, or a crash of the machine, leaves the
    previous file whole, and two writers never share a temporary file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o644)  # mkstemp's is owner-only; a record file never was
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def write_json(path, data):
    """Write `data` as indented JSON, all or nothing like write_whole."""
    write_whole(path, json.dumps(data, indent=2))


class NightFolder:
    """One night's folder, ~/.night-flow/<owner>-<repo>/<night id>: where each of its files
    is, and its record files read and written whole. A fixed file's path is a property; a
    method gives the path of one that needs a key (a ticket, a run)."""

    def __init__(self, path):
        self.path = Path(path)

    # -- the paths
    @property
    def worktrees(self):
        return self.path / WORKTREES

    def worktree(self, key):
        """A ticket's worktree (or the night review's, key "review")."""
        return self.worktrees / str(key)

    @property
    def tmps(self):
        return self.path / TMP

    def tmp(self, key):
        """A ticket's temp folder (or the review's, key "night")."""
        return self.tmps / str(key)

    @property
    def runs(self):
        return self.path / RUNS

    def run_file(self, n, kind, stamp):
        return self.runs / f"{n}-{kind}-{stamp}.json"

    @property
    def images(self):
        return self.path / IMAGES

    def images_of(self, n):
        """Ticket `n`'s evidence files."""
        return self.images / str(n)

    @property
    def results(self):
        return self.path / RESULTS

    @property
    def kept_work(self):
        """The repo's kept work, beside its nights: no night's cleaning removes it (#482)."""
        return self.path.parent / "kept-work.json"

    @property
    def log(self):
        return self.path / LOG

    @property
    def report(self):
        return self.path / REPORT

    @property
    def page(self):
        return self.path / PAGE

    def drop_report(self):
        """Delete the report and its page, if any: an earlier start's, of a night not done."""
        for path in (self.report, self.page):
            with contextlib.suppress(FileNotFoundError):
                path.unlink()

    @property
    def snapshot(self):
        """Where the queue as the night started is kept."""
        return self.path / SNAPSHOT

    @property
    def review(self):
        return self.path / REVIEW

    @property
    def fix(self):
        return self.path / FIX

    @property
    def follow_ups(self):
        return self.path / FOLLOW_UPS

    @property
    def failing_note(self):
        return self.path / FAILING_NOTE

    @property
    def failing_checks(self):
        return self.path / FAILING_CHECKS

    def started(self):
        """Whether it got its queue (a snapshot)."""
        return self.snapshot.exists()

    def finished(self):
        """Whether it wrote its end report."""
        return self.report.exists()

    def has(self, name):
        return (self.path / name).exists()

    def text(self, name):
        """A file's text, or None when it is missing."""
        p = self.path / name
        return p.read_text() if p.exists() else None

    # -- record files
    def read_snapshot(self):
        """The queue as the night started, for the report: never fails, a missing one is empty."""
        return json.loads(self.text(SNAPSHOT) or '{"tickets": []}')

    def strict_snapshot(self):
        """The queue as the night started, for the night itself: None when snapshot.json is
        missing or can't be read (lost, or cut off by an older night-flow), which stops the
        night before any ticket. The report reads read_snapshot() instead, which never fails."""
        with contextlib.suppress(OSError, ValueError):
            snap = json.loads(self.text(SNAPSHOT) or "null")
            return snap if isinstance(snap, dict) and "tickets" in snap else None
        return None

    def write_snapshot(self, snap):
        write_whole(self.snapshot, json.dumps(snap))

    def write_review(self, text):
        write_whole(self.review, text)

    def review_stopped(self, note, error):
        """review.md for a review that stopped, led by `note`; the report reads it as one."""
        self.write_review(f"{note}Review stopped: {stopped_once(str(error))}")

    def read_fix(self):
        text = self.text(FIX)
        return json.loads(text) if text else None

    def write_fix(self, fix):
        write_json(self.fix, fix)

    def drop_fix(self):
        self.fix.unlink(missing_ok=True)

    def read_failing_note(self):
        """The note for the agents on the checks already failing on the default branch before
        the night, or ""."""
        return self.text(FAILING_NOTE) or ""

    def read_failing_checks(self):
        """The names of the checks already failing on the default branch before the night, as
        recorded when it first opened, or None before that (#322)."""
        text = self.text(FAILING_CHECKS)
        return None if text is None else set(json.loads(text))

    def write_failing(self, note, names):
        """Record what already fails: the `note` for the agents (nothing failing leaves no
        file), and the checks' `names` for the script, always."""
        if note:
            write_whole(self.failing_note, note)
        else:
            self.failing_note.unlink(missing_ok=True)
        write_json(self.failing_checks, sorted(names))

    def read_follow_ups(self):
        """Every follow-up the night's agents noted, and those they resolved, in order."""
        return json.loads(self.text(FOLLOW_UPS) or "[]")

    def add_follow_ups(self, found):
        if found:
            write_json(self.follow_ups, self.read_follow_ups() + found)

    def resolve_follow_ups(self, ticket):
        """`ticket`'s PR merged (a number, or "night" for the night fix): the follow-ups its
        runs said they resolved count as resolved now (#320)."""
        found = self.read_follow_ups()
        mine = [f for f in found if f.get("ticket") == ticket and "pending" in f]
        for f in mine:
            f["resolved"] = f.pop("pending")
        if mine:
            write_json(self.follow_ups, found)

    def drop_pending(self, ticket):
        """`ticket`'s run was undone (cut off, to run again): the follow-ups it said it resolved
        go with it, so a later merge of its re-run doesn't count them (#320)."""
        found = self.read_follow_ups()
        kept = [f for f in found if not (f.get("ticket") == ticket and "pending" in f)]
        if len(kept) != len(found):
            write_json(self.follow_ups, kept)

    # -- the agent runs' files
    def read_runs(self):
        """The night's agent runs from runs/<ticket>-<kind>-<HHMMSS>.json, oldest first; `data`
        is {} for a file that isn't a JSON object (claude -p's stderr)."""
        out = []
        for f in self.runs.glob("*.json"):
            try:
                data = json.loads(f.read_text())
            except ValueError:
                data = None
            data = data if isinstance(data, dict) else {}
            cost = usd(data.get("total_cost_usd"))
            # <ticket>-<kind>-<HHMMSS>, a kind may hold a dash; a file without its time is
            # <ticket>-<kind>
            key, _, rest = f.stem.partition("-")
            kind = rest.rpartition("-")[0] or rest
            out.append(Run(f.name, key, kind, f.stat().st_mtime, cost, data))
        return sorted(out, key=lambda r: r.when)

    def run_names(self):
        """The run files' names, sorted."""
        return sorted(r.name for r in self.runs.glob("*.json"))
