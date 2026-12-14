"""night.log: each line a night writes to it, in the one format it is read back in."""

import collections
import re

from ..text import elapsed, who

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
        """Ticket `n` starts; `labels` as the board shows them ("lane:ui, solo"), none with ""."""
        self.write(f"start #{n} {title}" + (f" [{labels}]" if labels else ""))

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

    def fix_left(self, why):
        """The night fix committed nothing and left every finding to the owner, for `why`."""
        self.write(f"review fix left to the owner: {why}")


WAITING = "waiting for"  # a Doing that is a wait: the timeline draws it grey
WAITING_FOR_CI = f"{WAITING} CI on PR"  # the CI wait's Doing, then the PR's number


def doing_line(key, text, seconds):
    """What a ticket (or the night's review, or the queue) does now, as the heartbeat writes it
    to night.log: the timeline reads its waits ("#3 waiting for CI on PR 7 (5 min)")."""
    said = text if text.startswith(f"{who(key)} ") else f"{who(key)} {text}"  # no "night night"
    return f"{said} ({elapsed(seconds)})"


# what the readers return for each machine-read line; a ticket is its number as text
StartLine = collections.namedtuple("StartLine", "ticket labels")  # labels None: none shown
MergedLine = collections.namedtuple("MergedLine", "ticket")
StopLine = collections.namedtuple("StopLine", "ticket reason")
NightStopLine = collections.namedtuple("NightStopLine", "reason")


# what a start line's [...] holds (Candidate.tags): a lane, solo, or both; any other
# bracketed text is the title's own (#484 L2)
LABEL = r"(?:lane:[^,\]]+|solo)"
LABELS = rf"{LABEL}(?:, {LABEL})*"


def event(msg):
    """The machine-read line `msg` (a Line's msg) as one of the events above, else None."""
    m = re.match(r"start #(\d+) ", msg)
    if m:
        labels = re.fullmatch(rf"start #\d+ .* \[({LABELS})\]", msg)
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


def append(log, at, msg, kind=None):
    """A timed line (timed_line()) at the end of night.log, at the path `log`."""
    with open(log, "a") as f:
        f.write(timed_line(at, msg, kind))


def append_raw(log, text):
    """Untimed text at the end of night.log (a traceback): read as part of the line before it."""
    with open(log, "a") as f:
        f.write(text)


LOG_LINE = re.compile(r"(\d\d):(\d\d):(\d\d) (?:\[([a-z-]+)\] )?(.*)")  # time, [kind], text

# seconds from the log's first day, HH:MM:SS, the text, and its kind tag (None: untagged)
Line = collections.namedtuple("Line", "at time msg kind", defaults=(None,))


def read_log(log):
    """night.log's timed lines, from the path `log`. A line without a time (a traceback, or a
    message with gh's or a command's output in it) belongs to the timed line before it. Past
    midnight the seconds go on growing."""
    out, day, last = [], 0, None
    for text in log.read_text(errors="replace").splitlines() if log.exists() else []:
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
