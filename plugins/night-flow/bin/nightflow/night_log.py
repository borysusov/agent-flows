"""night.log: each line a night writes to it, in the one format the report reads it back in."""

import collections
import re
from pathlib import Path

from .text import elapsed, who

LOG = "night.log"  # in the night's folder

TICKET_STOPPED, NIGHT_STOPPED = "TICKET STOPPED: ", "NIGHT STOPPED: "
STOP_LINES = (TICKET_STOPPED, NIGHT_STOPPED)  # night.log lines of the stops themselves


class NightLog:
    """The lines the report reads back from night.log, each through its own writer, so their
    text stays as past nights have it. `write(msg, kind=None)` writes one (Say.log: the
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


def timed_line(at, msg, kind=None):
    """One line of night.log as written: `at` (HH:MM:SS), its kind tag, if any, as "[ci]",
    and `msg`. LOG_LINE reads it back."""
    tag = f"[{kind}] " if kind else ""
    return f"{at} {tag}{msg}\n"


LOG_LINE = re.compile(r"(\d\d):(\d\d):(\d\d) (?:\[([a-z-]+)\] )?(.*)")  # time, [kind], text

# seconds from the log's first day, HH:MM:SS, the text, and its kind tag (None: untagged)
Line = collections.namedtuple("Line", "at time msg kind", defaults=(None,))


def read_log(folder):
    """night.log's timed lines, in the night `folder` (its path). A line without a time (a
    traceback, or a message with gh's or a command's output in it) belongs to the timed line
    before it. Past midnight the seconds go on growing."""
    p = Path(folder) / LOG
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
