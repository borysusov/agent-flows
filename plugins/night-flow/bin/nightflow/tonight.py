"""A past or running night read back whole from its folder, as the report reads it (a Tonight)."""

import collections
import json

from .core import NIGHT
from .night_folder import RESULTS, REVIEW, NightFolder
from .night_log import read_log, spans
from .text import usd

Run = collections.namedtuple("Run", "name key kind when cost data")

# the night's files as the report reads them; `took` is spans() of the log
Tonight = collections.namedtuple(
    "Tonight", "results night snap runs log took fix review follow", defaults=((),)
)


def read_runs(folder):
    """The night's agent runs from runs/<ticket>-<kind>-<HHMMSS>.json, oldest first; `data` is
    {} for a file that isn't a JSON object (claude -p's stderr)."""
    out = []
    for f in NightFolder(folder).runs.glob("*.json"):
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


def run_names(folder):
    """The run files' names, sorted."""
    return sorted(r.name for r in NightFolder(folder).runs.glob("*.json"))


def read_night(folder):
    """The night's files in `folder` (its path), for the report: results.json (its `_night`
    apart), snapshot.json, runs/, night.log, fix.json and review.md (None when missing)."""
    night = NightFolder(folder)
    results = json.loads(night.text(RESULTS) or "{}")
    log = read_log(folder)
    return Tonight(
        results=results,
        night=results.pop(NIGHT, {}),
        snap=night.read_snapshot(),
        runs=read_runs(folder),
        log=log,
        took=spans(log),
        fix=night.read_fix(),
        review=night.text(REVIEW),
        follow=tuple(night.follow_ups()),
    )
