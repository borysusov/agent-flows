"""An agent run's `claude -p` command line: what it may do, on which model and budget."""

import collections
import json

from ..core import PLUGIN, STATUS_SCHEMA

# what the launch runs: the claude -p command line `argv`, for `ticket` (its number, or "night")
# and `kind`, its step's run name
AgentCommand = collections.namedtuple("AgentCommand", "argv ticket kind")


def agent_cmd(cfg, prompt, kind, wt, schema=STATUS_SCHEMA):
    """The `claude -p` command line for one agent run in worktree `wt`."""
    # --strict-mcp-config drops the repo's own .mcp.json too, unless it is named here
    mcp = wt / ".mcp.json"
    return [
        "claude",
        "-p",
        prompt,
        *(["--mcp-config", str(mcp)] if mcp.exists() else []),
        # the agent reads the ticket from handoff("ticket"), never straight from GitHub
        "--disallowedTools",
        "Bash(git push:*)",
        "Bash(gh pr merge:*)",
        "Bash(gh issue:*)",
        "Bash(gh api:*)",
        # repo settings only, not the machine owner's own skills, hooks and MCP servers. Not --bare: it would
        # also skip night-flow's guard hook, which --plugin-dir loads.
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--plugin-dir",
        str(PLUGIN),
        "--model",
        cfg["model"],
        "--permission-mode",
        "auto",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(cfg["maxBudgetUsd"]),
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema),
    ]
