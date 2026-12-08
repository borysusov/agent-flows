"""A night's folder: the paths in it, its record files, and night.log's writers and readers."""

import collections
import contextlib
import json
import os
import re
from pathlib import Path

from .core import NIGHT
from .text import elapsed, usd, who

# -- the paths ---------------------------------------------------------------------------
RESULTS = "results.json"  # each ticket's record, and the night's own (Tickets)
SNAPSHOT = "snapshot.json"  # the queue as the night started
LOG = "night.log"
REVIEW = "review.md"  # the night review's text
FIX = "fix.json"  # the night fix: its findings, status and PR
FOLLOW_UPS = "follow-ups.json"  # what agents found outside their ticket
ALREADY_FAILING = "already-failing.md"  # failures on the default branch; each worktree gets a copy
KNOWN_FAILING = "already-failing.json"  # their check names, recorded once when the night opens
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


def write_json(path, data):
    """Write `data` as JSON all at once: to a temporary file beside `path`, then renamed over it,
    so a write cut off half-way leaves the previous file whole."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


class NightFolder:
    """One night's folder, ~/.night-flow/<owner>-<repo>/<night id>: where each of its files
    is, and its record files read and written whole."""

    def __init__(self, path):
        self.path = Path(path)

    @property
    def worktrees(self):
        return self.path / WORKTREES

    def worktree(self, key):
        """A ticket's worktree (or the night review's, key "review")."""
        return self.worktrees / str(key)

    def tmp(self, key=None):
        """The temp folders, or one ticket's (or the review's, key "night")."""
        return self.path / TMP if key is None else self.path / TMP / str(key)

    @property
    def runs(self):
        return self.path / RUNS

    def run_file(self, n, kind, stamp):
        return self.runs / f"{n}-{kind}-{stamp}.json"

    def images(self, n=None):
        return self.path / IMAGES if n is None else self.path / IMAGES / str(n)

    @property
    def results(self):
        return self.path / RESULTS

    @property
    def log(self):
        return self.path / LOG

    @property
    def report(self):
        return self.path / REPORT

    @property
    def page(self):
        return self.path / PAGE

    def started(self):
        """Whether it got its queue (a snapshot)."""
        return (self.path / SNAPSHOT).exists()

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
        missing or can't be read (a crash while it was written), which stops the night before
        any ticket. The report reads read_snapshot() instead, which never fails."""
        with contextlib.suppress(OSError, ValueError):
            snap = json.loads(self.text(SNAPSHOT) or "null")
            return snap if isinstance(snap, dict) and "tickets" in snap else None
        return None

    def snapshot_path(self):
        """Where the queue as the night started is kept."""
        return self.path / SNAPSHOT

    def write_snapshot(self, snap):
        (self.path / SNAPSHOT).write_text(json.dumps(snap))

    def write_review(self, text):
        (self.path / REVIEW).write_text(text)

    def review_stopped(self, note, error):
        """review.md for a review that stopped, led by `note`; the report reads it as one."""
        self.write_review(f"{note}Review stopped: {error}")

    def read_fix(self):
        text = self.text(FIX)
        return json.loads(text) if text else None

    def write_fix(self, fix):
        (self.path / FIX).write_text(json.dumps(fix, indent=2))

    def drop_fix(self):
        if self.has(FIX):
            (self.path / FIX).unlink()

    def known_failures(self):
        """The checks already failing on the default branch before the night, or ""."""
        p = self.path / ALREADY_FAILING
        return p.read_text() if p.is_file() else ""

    def known_failing(self):
        """The names of the checks already failing on the default branch before the night, as
        recorded when it first opened, or None before that (#322)."""
        text = self.text(KNOWN_FAILING)
        return None if text is None else set(json.loads(text))

    def write_known_failures(self, text, names):
        """Record what already fails: `text` for the agents (nothing failing leaves no file),
        and the checks' `names` for the script, always."""
        p = self.path / ALREADY_FAILING
        if text:
            p.write_text(text)
        elif p.exists():
            p.unlink()
        write_json(self.path / KNOWN_FAILING, sorted(names))

    def follow_ups(self):
        """Every follow-up the night's agents noted, and those they resolved, in order."""
        return json.loads(self.text(FOLLOW_UPS) or "[]")

    def add_follow_ups(self, found):
        if found:
            write_json(self.path / FOLLOW_UPS, self.follow_ups() + found)

    def resolve_follow_ups(self, ticket):
        """`ticket`'s PR merged (a number, or "night" for the night fix): the follow-ups its
        runs said they resolved count as resolved now (#320)."""
        found = self.follow_ups()
        mine = [f for f in found if f.get("ticket") == ticket and "pending" in f]
        for f in mine:
            f["resolved"] = f.pop("pending")
        if mine:
            write_json(self.path / FOLLOW_UPS, found)

    def drop_pending(self, ticket):
        """`ticket`'s run was undone (cut off, to run again): the follow-ups it said it resolved
        go with it, so a later merge of its re-run doesn't count them (#320)."""
        found = self.follow_ups()
        kept = [f for f in found if not (f.get("ticket") == ticket and "pending" in f)]
        if len(kept) != len(found):
            write_json(self.path / FOLLOW_UPS, kept)

    # -- night.log
    def append(self, at, msg, kind=None):
        """A timed line in night.log: HH:MM:SS, its kind tag, if any, as "[ci]", and `msg`."""
        tag = f"[{kind}] " if kind else ""
        with open(self.log, "a") as f:
            f.write(f"{at} {tag}{msg}\n")

    def append_raw(self, text):
        """Untimed text in night.log (a traceback): read as part of the line before it."""
        with open(self.log, "a") as f:
            f.write(text)


# -- night.log's machine-read lines: one writer each, and their readers --------------------
TICKET_STOPPED, NIGHT_STOPPED = "TICKET STOPPED: ", "NIGHT STOPPED: "
STOP_LINES = (TICKET_STOPPED, NIGHT_STOPPED)  # night.log lines of the stops themselves


class NightLog:
    """The lines the report reads back from night.log, each through its own writer, so their
    text stays as past nights have it. `write(msg, kind=None)` writes one (Night.log: the
    terminal too); any other line is a note(), read by nothing but a person. A line about one
    ticket starts with "#<n> ", which the report's timeline reads as that ticket's."""

    def __init__(self, write):
        self.write = write

    def note(self, text, kind=None):
        self.write(text, kind=kind)

    def started(self, n, title, labels):
        """Ticket `n` starts; `labels` as the board shows them."""
        self.write(f"start #{n} {title} [{labels}]")

    def merged(self, n):
        self.write(f"#{n} merged")

    def stopped(self, n, reason):
        """Ticket `n` stopped with `reason`, a Reason: its kind tags the line."""
        self.write(f"{TICKET_STOPPED}#{n} {reason}", kind=reason.kind)

    def night_stopped(self, reason):
        """The night stopped with `reason`, a Reason: its kind tags the line."""
        self.write(f"{NIGHT_STOPPED}{reason}", kind=reason.kind)

    def run_started(self, n, run):
        """An agent run for step `run` on ticket `n` starts; the report times it from here."""
        self.write(f"#{n} {run} run started")

    def run_cost(self, n, run, dollars):
        self.write(f"#{n} {run} run: ${dollars:.2f}")

    def reviewing(self, base, merged):
        self.write(f"reviewing {base} ({merged} merged tickets)")

    def fixing(self, findings, branch):
        self.write(f"fixing {findings} review findings on {branch}")

    def fix_merged(self):
        self.write("review fix merged")


WAITING = "waiting for"  # a Doing that is a wait: the timeline draws it grey
WAITING_FOR_CI = f"{WAITING} CI on PR"  # the CI wait's Doing, then the PR's number


def doing_line(key, text, seconds):
    """What a ticket (or the night's review, or the queue) does now, as the heartbeat writes it
    to night.log: the timeline reads its waits ("#3 waiting for CI on PR 7 (5 min)")."""
    return f"{who(key)} {text} ({elapsed(seconds)})"


# what the readers return for each machine-read line; a ticket is its number as text
StartLine = collections.namedtuple("StartLine", "ticket labels")  # labels None: none shown
MergedLine = collections.namedtuple("MergedLine", "ticket")
StopLine = collections.namedtuple("StopLine", "ticket reason")
NightStopLine = collections.namedtuple("NightStopLine", "reason")


def event(msg):
    """The machine-read line `msg` (a Line's msg) as one of the events above, else None."""
    m = re.match(r"start #(\d+) ", msg)
    if m:
        labels = re.fullmatch(r"start #\d+ .*\[([^\]]*)\]", msg)
        return StartLine(m.group(1), labels.group(1) if labels else None)
    m = re.fullmatch(r"#(\d+) merged", msg)
    if m:
        return MergedLine(m.group(1))
    m = re.match(rf"{TICKET_STOPPED}#(\d+) (.*)", msg, re.S)
    if m:
        return StopLine(*m.groups())
    if msg.startswith(NIGHT_STOPPED):
        return NightStopLine(msg[len(NIGHT_STOPPED) :])
    return None


def stop_line(log, ticket=None, night=None):
    """The first Line of ticket `ticket`'s stop, or of the night's stop whose reason starts
    with `night`; None when there is none."""
    for line in log:
        e = event(line.msg)
        if (isinstance(e, StopLine) and e.ticket == ticket) or (
            isinstance(e, NightStopLine) and night is not None and e.reason.startswith(night)
        ):
            return line
    return None


def is_stop(msg):
    """Whether `msg` is a stop's own line, a ticket's or the night's."""
    return msg.startswith(STOP_LINES)


LOG_LINE = re.compile(r"(\d\d):(\d\d):(\d\d) (?:\[([a-z-]+)\] )?(.*)")  # time, [kind], text

# seconds from the log's first day, HH:MM:SS, the text, and its kind tag (None: untagged)
Line = collections.namedtuple("Line", "at time msg kind", defaults=(None,))


def read_log(state):
    """night.log's timed lines. A line without a time (a traceback, or a message with gh's or a
    command's output in it) belongs to the timed line before it. Past midnight the seconds go on
    growing."""
    p = NightFolder(state).log
    out, day, last = [], 0, None
    for text in p.read_text(errors="replace").splitlines() if p.exists() else []:
        m = LOG_LINE.fullmatch(text)
        if not m:
            if out:
                out[-1] = out[-1]._replace(msg=f"{out[-1].msg}\n{text}")
            continue
        h, mi, s, kind, msg = m.groups()
        t = int(h) * 3600 + int(mi) * 60 + int(s)
        if last is not None and t < last - 12 * 3600:
            day += 86400
        last = t
        out.append(Line(day + t, f"{h}:{mi}:{s}", msg, kind))
    return out


def labels_of(log):
    """{ticket: its labels as its start line shows them}."""
    out = {}
    for line in log:
        e = event(line.msg)
        if isinstance(e, StartLine) and e.labels is not None:
            out[e.ticket] = e.labels
    return out


def spans(log):
    """{ticket: seconds from its start to its merge or stop} from night.log."""
    start, end = {}, {}
    for line in log:
        e = event(line.msg)
        if isinstance(e, StartLine):
            start[e.ticket] = line.at  # a ticket run again: from its last start
        if isinstance(e, (MergedLine, StopLine)):
            end[e.ticket] = line.at
    return {k: end[k] - start[k] for k in start if k in end and end[k] >= start[k]}


# one piece of a ticket's night: an agent run (its kind and cost) or a wait (cost None)
Piece = collections.namedtuple("Piece", "kind start end cost")


def ticket_of(msg):
    """(ticket, rest) for a night.log line about one ticket or the night's review, else None."""
    for pattern in (r"start #(\d+) (.*)", rf"{TICKET_STOPPED}#(\d+) (.*)", r"#(\d+|night) (.*)"):
        m = re.fullmatch(pattern, msg, re.S)
        if m:
            return m.groups()
    m = re.fullmatch(r"night (waiting for .*)|review fix (merged)|(reviewing|fixing) .*", msg, re.S)
    return ("night", m.group(1) or m.group(2) or m.group(0)) if m else None


def timeline(log):
    """{ticket: [Piece]} from night.log, never from a run file's duration_ms (#110). An agent run
    lasts from its `run started` line (a night from before 0.4.33: the ticket's line before it)
    to its `run: $` line; a wait (CI, a slot) from its first `waiting for` line to the
    ticket's next line."""
    out, last, opened, wait = {}, {}, {}, {}
    for line in log:
        found = ticket_of(line.msg)
        if not found:
            continue
        key, rest = found
        if rest.startswith(WAITING):
            wait.setdefault(key, (line.at, "CI" if rest.startswith(f"{WAITING} CI") else "wait"))
            continue
        if key in wait:
            at, kind = wait.pop(key)
            out.setdefault(key, []).append(Piece(kind, at, line.at, None))
        m = re.fullmatch(r"(\S+) run started", rest)
        if m:
            opened[key, m.group(1)] = line.at
            continue
        m = re.fullmatch(r"(\S+) run: \$([\d.]+)", rest)
        if m:
            start = opened.pop((key, m.group(1)), last.get(key, line.at))
            out.setdefault(key, []).append(Piece(m.group(1), start, line.at, float(m.group(2))))
        if " agent running (" not in rest:
            last[key] = line.at
    return out


# -- the night as the report reads it -----------------------------------------------------
REVIEW_NOT_DONE = re.compile(r"(The review read the code .*?\n\n)?Review \w+: ", re.S)

MAX_EVIDENCE = 10  # lines per gap; the rest are counted

Run = collections.namedtuple("Run", "name key kind when cost data")

# the night's files as the report reads them; `took` is spans() of the log
Tonight = collections.namedtuple(
    "Tonight", "results night snap runs log took fix review follow", defaults=((),)
)


def read_runs(state):
    """The night's agent runs from runs/<ticket>-<kind>-<HHMMSS>.json, oldest first; `data` is
    {} for a file that isn't a JSON object (claude -p's stderr)."""
    out = []
    for f in NightFolder(state).runs.glob("*.json"):
        try:
            data = json.loads(f.read_text())
        except ValueError:
            data = None
        data = data if isinstance(data, dict) else {}
        cost = usd(data.get("total_cost_usd"))
        parts = f.stem.split("-")  # <ticket>-<kind>-<HHMMSS>, a kind may hold a dash
        key, kind = parts[0], "-".join(parts[1:-1]) if len(parts) > 2 else ([*parts, ""][1])
        out.append(Run(f.name, key, kind, f.stat().st_mtime, cost, data))
    return sorted(out, key=lambda r: r.when)


def run_names(state):
    """The run files' names, sorted."""
    return sorted(r.name for r in NightFolder(state).runs.glob("*.json"))


def read_night(state):
    """The night's files, for the report: results.json (its `_night` apart), snapshot.json,
    runs/, night.log, fix.json and review.md (None when missing)."""
    folder = NightFolder(state)
    results = json.loads(folder.text(RESULTS) or "{}")
    log = read_log(state)
    return Tonight(
        results=results,
        night=results.pop(NIGHT, {}),
        snap=folder.read_snapshot(),
        runs=read_runs(state),
        log=log,
        took=spans(log),
        fix=folder.read_fix(),
        review=folder.text(REVIEW),
        follow=tuple(folder.follow_ups()),
    )
