"""Reading a night's files back: results, runs, night.log."""

import collections
import json
import re

from .core import NIGHT, usd

LOG_LINE = re.compile(r"(\d\d):(\d\d):(\d\d) (?:\[([a-z-]+)\] )?(.*)")  # time, [kind], text


REVIEW_NOT_DONE = re.compile(r"(The review read the code .*?\n\n)?Review \w+: ", re.S)


Run = collections.namedtuple("Run", "name key kind when cost data")


# the night's files as the report reads them; `took` is spans() of the log
Tonight = collections.namedtuple("Tonight", "results night snap runs log took fix review")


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
    )


def read_log(state):
    """night.log's timed lines. A line without a time (a traceback, or a message with gh's or a
    gate's output in it) belongs to the timed line before it. Past midnight the seconds go on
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
