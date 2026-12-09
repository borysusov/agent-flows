"""Night files: a night read back whole from its night folder, as the report reads it."""

import collections
import json

from ..core import NIGHT
from .night_folder import RESULTS, REVIEW, NightFolder
from .night_log import read_log
from .timeline import spans

# a night's files as the report reads them back (the glossary's night files); `took` is
# spans() of the log, `night` results.json's own record of the night
NightFiles = collections.namedtuple(
    "NightFiles", "results night snap runs log took fix review follow", defaults=((),)
)


def read_night(folder_path):
    """The night's files in its night folder at `folder_path`, for the report: results.json
    (its `_night` apart), snapshot.json, runs/, night.log, fix.json and review.md (None when
    missing)."""
    folder = NightFolder(folder_path)
    results = json.loads(folder.text(RESULTS) or "{}")
    log = read_log(folder.log)
    return NightFiles(
        results=results,
        night=results.pop(NIGHT, {}),
        snap=folder.read_snapshot(),
        runs=folder.read_runs(),
        log=log,
        took=spans(log),
        fix=folder.read_fix(),
        review=folder.text(REVIEW),
        follow=tuple(folder.read_follow_ups()),
    )
