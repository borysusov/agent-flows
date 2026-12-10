"""The report's timeline: the time each ticket spent in each piece of its night, from night.log."""

import collections
import re

from .night_log import TICKET_STOPPED, WAITING, MergedLine, StartLine, StopLine, event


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
    m = re.fullmatch(
        r"night (waiting for .*)|review fix (merged|committed)|(reviewing|fixing) .*", msg, re.S
    )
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
