"""A night's files: results, runs and night.log, written whole and read back."""

import collections
import json
import os
import re

from .core import NIGHT
from .text import usd

LOG_LINE = re.compile(r"(\d\d):(\d\d):(\d\d) (?:\[([a-z-]+)\] )?(.*)")  # time, [kind], text


REVIEW_NOT_DONE = re.compile(r"(The review read the code .*?\n\n)?Review \w+: ", re.S)


def write_json(path, data):
    """Write `data` as JSON all at once: to a temporary file beside `path`, then renamed over it,
    so a write cut off half-way leaves the previous file whole."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


Run = collections.namedtuple("Run", "name key kind when cost data")


# the night's files as the report reads them; `took` is spans() of the log
Tonight = collections.namedtuple(
    "Tonight", "results night snap runs log took fix review follow", defaults=((),)
)


FOLLOW_UPS = "follow-ups.json"  # in the night's folder: what agents found outside their ticket


def follow_ups(answer):
    """The well-formed follow-ups in an agent's answer: [{title, why}], each cut short. A
    missing or malformed list gives none; it never stops a ticket (#118)."""
    items = (answer or {}).get("followUps") if isinstance(answer, dict) else None
    out = []
    for x in items if isinstance(items, list) else []:
        title = x.get("title") if isinstance(x, dict) else None
        if isinstance(title, str) and title.strip():
            why = x.get("why") if isinstance(x.get("why"), str) else ""
            out.append({"title": " ".join(title.split())[:120], "why": " ".join(why.split())[:300]})
    return out


def follow_up_key(title):
    """A follow-up's title with case, spaces and end punctuation aside."""
    return re.sub(r"[\s.:;!]+$", "", " ".join(title.lower().split()))


def merged_follow_ups(found):
    """The open follow-ups from every agent, the same title once: [{title, why, tickets}], in
    the order first found. One a later run named in `resolved` is left out (#249)."""
    merged = {}
    for f in found:
        if "resolved" in f:
            merged.pop(follow_up_key(f["resolved"]), None)
            continue
        key = follow_up_key(f["title"])
        m = merged.setdefault(key, {"title": f["title"], "why": f["why"], "tickets": []})
        if f["ticket"] not in m["tickets"]:
            m["tickets"].append(f["ticket"])
        m["why"] = m["why"] or f["why"]
    return list(merged.values())


def resolved(answer):
    """The follow-up titles an agent's answer says its change addressed (#249)."""
    items = (answer or {}).get("resolved") if isinstance(answer, dict) else None
    return [x for x in items if isinstance(x, str) and x.strip()] if isinstance(items, list) else []


def follow_up_line(f):
    """One follow-up as the report and the end box show it."""
    where = ", ".join(f"#{t}" if str(t).isdigit() else f"the {t} review" for t in f["tickets"])
    return f"{f['title']} ({where})" + (f": {f['why']}" if f["why"] else "")


# seconds from the log's first day, HH:MM:SS, the text, and its kind tag (None: untagged)
Line = collections.namedtuple("Line", "at time msg kind", defaults=(None,))


MAX_EVIDENCE = 10  # lines per gap; the rest are counted


def read_runs(state):
    """The night's agent runs from runs/<ticket>-<kind>-<HHMMSS>.json, oldest first; `data` is
    {} for a file that isn't a JSON object (claude -p's stderr)."""
    out = []
    for f in (state / "runs").glob("*.json"):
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


def read_night(state):
    """The night's files, for the report: results.json (its `_night` apart), snapshot.json,
    runs/, night.log, fix.json and review.md (None when missing)."""

    def text(name):
        return (state / name).read_text() if (state / name).exists() else None

    results = json.loads(text("results.json") or "{}")
    log = read_log(state)
    fix = text("fix.json")
    return Tonight(
        results=results,
        night=results.pop(NIGHT, {}),
        snap=json.loads(text("snapshot.json") or '{"tickets": []}'),
        runs=read_runs(state),
        log=log,
        took=spans(log),
        fix=json.loads(fix) if fix else None,
        review=text("review.md"),
        follow=tuple(json.loads(text(FOLLOW_UPS) or "[]")),
    )


def read_log(state):
    """night.log's timed lines. A line without a time (a traceback, or a message with gh's or a
    command's output in it) belongs to the timed line before it. Past midnight the seconds go on
    growing."""
    p = state / "night.log"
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


def spans(log):
    """{ticket: seconds from its start to its merge or stop} from night.log."""
    start, end = {}, {}
    for line in log:
        m = re.match(r"start #(\d+) ", line.msg)
        if m:
            start[m.group(1)] = line.at  # a ticket run again: from its last start
        m = re.fullmatch(r"#(\d+) merged", line.msg) or re.match(
            r"TICKET STOPPED: #(\d+) ", line.msg
        )
        if m:
            end[m.group(1)] = line.at
    return {k: end[k] - start[k] for k in start if k in end and end[k] >= start[k]}


# one piece of a ticket's night: an agent run (its kind and cost) or a wait (cost None)
Piece = collections.namedtuple("Piece", "kind start end cost")


def ticket_of(msg):
    """(ticket, rest) for a night.log line about one ticket or the night's review, else None."""
    for pattern in (r"start #(\d+) (.*)", r"TICKET STOPPED: #(\d+) (.*)", r"#(\d+|night) (.*)"):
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
        if rest.startswith("waiting for"):
            wait.setdefault(key, (line.at, "CI" if rest.startswith("waiting for CI") else "wait"))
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
