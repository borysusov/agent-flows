"""The new code's command line: `night-flow start --v2` starts a night in this checkout."""

import datetime
import sys
from pathlib import Path

from . import night
from .outside import Outside, Stop

USAGE = "usage: night-flow start --v2   (tonight's queue, the new code; no other flags yet)"


def main(argv):
    """Run `argv` (["night-flow", "start", "--v2"]); return the exit code."""
    if argv[1:] != ["start", "--v2"]:
        print(USAGE, file=sys.stderr)
        return 2
    outside = Outside()
    try:
        top = Path(outside.call("git", ["rev-parse", "--show-toplevel"], check=True).strip())
    except Stop as e:
        print(f"night-flow start --v2 runs in a checkout of the repo: {e.words}", file=sys.stderr)
        return 1
    return night.start(outside, top, Path.home(), datetime.date.today().isoformat())
