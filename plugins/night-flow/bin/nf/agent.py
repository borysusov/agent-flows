"""One agent run: its `claude -p` command, fenced by its environment, and its answer."""

import collections
import json
import os
from pathlib import Path

from .outside import Stop

PLUGIN = Path(__file__).resolve().parents[2]  # bin/nf/agent.py: the plugin's root
MODEL, BUDGET_USD = "claude-opus-5-5", 5

NOTES = ("decision", "by hand", "partial", "follow-up")  # the kinds of an agent's notes
# what an agent may answer: one of three statuses, its own words and notes for the owner; a
# review also lists its findings, and the code agent its check record
ANSWER = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question", "blocked"]},
        "message": {"type": "string"},
        "notes": {
            "type": "array",
            "description": "For the owner, who reads them in the night PR. Each choice the "
            "ticket and spec didn't settle (decision), each criterion only the owner can check "
            "(by hand, with what to do), the part of the ticket left undone (partial: the issue "
            "stays open), and each thing worth doing outside this change (follow-up, with a "
            "few-word topic: one follow-up per topic). Name no .night-flow file.",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(NOTES)},
                    "topic": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["kind", "text"],
            },
        },
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "exit": {"type": "integer"},
                    "tail": {"type": "string"},
                },
            },
        },
    },
    "required": ["status", "message"],
}
FINDINGS = {"findings": {"type": "array", "items": {"type": "string"}}}

# the fence: no GitHub token reaches an agent, and its pushes go to a path that is no repo
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
NO_PUSH = "/dev/null/night-flow-agents-do-not-push"
FENCE_GIT = (
    ("remote.origin.pushurl", NO_PUSH),
    ("credential.helper", ""),  # no stored credentials for a push to another URL
    ("commit.gpgsign", "false"),  # the owner's gpg would wait on a pinentry no one sees
)
FOREGROUND = {
    "CI": "1",  # test tools skip watch modes and prompts
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",  # a background wait would end the turn early
    "BASH_DEFAULT_TIMEOUT_MS": str(30 * 60 * 1000),
    "BASH_MAX_TIMEOUT_MS": str(30 * 60 * 1000),
    "GIT_TERMINAL_PROMPT": "0",
}

# an agent's answer: `status` done, question or blocked; `words` its own; `notes` for the owner;
# `findings` a review's; `checks` the code agent's check record; `cost` in USD
Answer = collections.namedtuple("Answer", "status words notes findings checks cost")


def schema(step):
    if not step.findings:
        return ANSWER
    return {
        **ANSWER,
        "properties": {**ANSWER["properties"], **FINDINGS},
        "required": [*ANSWER["required"], "findings"],
    }


def fenced_env(folder, n):
    """The environment of an agent run on ticket `n` in the night folder `folder`: no GitHub
    token and an empty gh config, a push URL that can't push, its own temp folder."""
    env = {k: v for k, v in os.environ.items() if k not in TOKENS}
    gh, tmp = folder / "gh", folder / "tmp" / str(n)
    for d in (gh, tmp):
        d.mkdir(parents=True, exist_ok=True)
    count = env.get("GIT_CONFIG_COUNT", "")
    at = int(count) if count.isdigit() else 0
    for i, (key, value) in enumerate(FENCE_GIT, at):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    env["GIT_CONFIG_COUNT"] = str(at + len(FENCE_GIT))
    return {**env, **FOREGROUND, "GH_CONFIG_DIR": str(gh), "TMPDIR": str(tmp)}


def command(step, n, wt, line=""):
    # --strict-mcp-config drops the repo's own .mcp.json too, unless it is named here
    mcp = wt / ".mcp.json"
    return [
        "-p",
        f"/night-flow:{step.skill} {n}" + (f"\n\n{line}" if line else ""),
        *(["--mcp-config", str(mcp)] if mcp.exists() else []),
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--plugin-dir",
        str(PLUGIN),
        "--model",
        MODEL,
        "--permission-mode",
        "auto",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(BUDGET_USD),
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema(step)),
    ]


def spent(out):
    """Whether a failed claude -p printed a run that cost money: it ran and ended, on its
    budget say, so its failure is its answer, and running it again would spend as much."""
    try:
        return (json.loads(out).get("total_cost_usd") or 0) > 0
    except (ValueError, AttributeError):
        return False


def run(outside, step, n, wt, folder, line=""):
    """Run `step`'s agent on ticket `n` in worktree `wt`, `line` the facts its skill reads
    after its name; return its Answer. A run with no answer raises Stop with what claude
    printed."""
    cmd = command(step, n, wt, line)
    out = outside.call("claude", cmd, cwd=wt, env=fenced_env(folder, n), check=spent)
    try:
        data = json.loads(out)
    except ValueError:
        raise Stop(f"the {step.name} printed no answer: {out.strip()[-300:]}") from None
    got = data.get("structured_output") if isinstance(data, dict) else None
    if not isinstance(got, dict):
        raise Stop(f"the {step.name} gave no answer: {out.strip()[-300:]}")
    return Answer(
        got.get("status"),
        got.get("message", ""),
        [x for x in got.get("notes") or [] if isinstance(x, dict) and x.get("kind") in NOTES],
        got.get("findings") or [],
        got.get("checks") or [],
        data.get("total_cost_usd") or 0,
    )
