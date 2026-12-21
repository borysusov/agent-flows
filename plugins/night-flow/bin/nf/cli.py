"""The new code's command line: `night-flow start --v2` starts a night in this checkout, and
`--resume` continues the latest one, cut off."""

import datetime
import sys
from pathlib import Path

from . import night
from .outside import Outside, Stop

USAGE = (
    "usage: night-flow start --v2 [--resume]   (tonight's queue, the new code; --resume "
    "continues the latest night, cut off)"
)


def main(argv):
    """Run `argv` (["night-flow", "start", "--v2"], and "--resume"); return the exit code."""
    if argv[1:] not in (["start", "--v2"], ["start", "--v2", "--resume"]):
        print(USAGE, file=sys.stderr)
        return 2
    outside = Outside()
    try:
        top = Path(outside.call("git", ["rev-parse", "--show-toplevel"], check=True).strip())
    except Stop as e:
        print(f"night-flow start --v2 runs in a checkout of the repo: {e.words}", file=sys.stderr)
        return 1
    date = datetime.date.today().isoformat()
    return night.start(outside, top, Path.home(), date, resume=argv[3:] == ["--resume"])
