#!/usr/bin/env python3
"""PreToolUse hook for Bash: in a night agent's run, keep the command it is starting in the
file NIGHT_FLOW_NOW names, so the live board shows what the agent is doing (#425).

Reads the hook JSON on stdin. Never blocks: it always exits 0, and outside a night's agent
run (no NIGHT_FLOW_NOW) it does nothing.
"""

import json
import os
import sys

NOW = "NIGHT_FLOW_NOW"  # night-flow sets it in each agent run's environment


def main():
    path = os.environ.get(NOW)
    if not path:
        return
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
        # written whole, then moved in place: the board never reads half a command
        with open(f"{path}.part", "w") as f:
            f.write(str(command))
        os.replace(f"{path}.part", path)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # the board just shows no command


if __name__ == "__main__":
    main()
