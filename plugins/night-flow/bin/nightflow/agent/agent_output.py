"""What an agent run's `claude -p` printed, as the script reads it: its answer, a budget hit,
a usage limit and its reset, and its run file's text."""

import collections
import datetime
import json
import re

from ..core import MONTHS, USAGE_LIMIT

# what a launch gives back: what the run printed (`stdout`, `stderr`), its exit `code`, its
# wall time in ms, measured by night-flow, and `late`: the launch stopped it at its time limit
Ran = collections.namedtuple("Ran", "stdout stderr code wall_ms late", defaults=(0, False))


def hit_budget(data):
    """A claude -p result that ended on --max-budget-usd."""
    return (
        data.get("subtype") == "error_max_budget_usd"
        or data.get("terminal_reason") == "budget_exhausted"
    )


def forced(data, answer):
    """A blocked `answer` that claude -p forced (#417): the agent ended its turn to wait for a
    background command, and its answer came from a turn that command's notification started,
    not from the agent's own end. A normal run's result has no origin and result_index 0."""
    notified = (data.get("origin") or {}).get("kind") == "task-notification"
    return answer.get("status") == "blocked" and (notified or (data.get("result_index") or 0) > 0)


def run_text(data):
    """A claude -p result's message and errors, as one string."""
    return f"{data.get('result') or ''} {' '.join(map(str, data.get('errors') or []))}"


def hit_usage_limit(data):
    """A claude -p result refused by the subscription's usage limit (not by maxBudgetUsd)."""
    return data.get("api_error") == "usage_limit_reached" or bool(
        USAGE_LIMIT.search(run_text(data))
    )


def usage_reset(data, at):
    """When the usage limit that refused this run resets, as a local time after `at`, or None.
    From rate_limit_info.resetsAt where claude -p gives it, else from the message text:
    "Claude AI usage limit reached|<epoch>" (older) or "... resets 3pm" / "resets Aug 8, 3:30pm"."""
    info = (data.get("api_error_params") or {}).get("rate_limit_info") or {}
    epoch = info.get("resetsAt")
    text = run_text(data)
    m = re.search(r"limit reached\|(\d{9,})", text)
    if not epoch and m:
        epoch = int(m.group(1))
    if epoch:
        return datetime.datetime.fromtimestamp(epoch)
    m = re.search(
        r"resets (?:at )?(?:([a-z]{3})\w* (\d{1,2}),? (?:at )?)?(\d{1,2})(?::(\d\d))?\s*([ap]m)?\b",
        text,
        re.I,
    )
    if not m or (not m.group(4) and not m.group(5)):  # a bare number is not a time
        return None
    month, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0) if half else int(hour)
    if hour > 23 or (month and month.lower() not in MONTHS):
        return None
    t = at.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
    if not month:
        return t if t > at else t + datetime.timedelta(days=1)
    try:
        t = t.replace(month=MONTHS.index(month.lower()) + 1, day=int(day))
        return t if t > at else t.replace(year=t.year + 1)
    except ValueError:  # no such day
        return None


def with_wall_time(text, wall_ms):
    """A run file's text with `wall_ms`, the run's wall time night-flow measured, beside the
    agent's own `duration_ms`, which can be far off (#256); text that isn't a JSON object
    is kept as it is."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict):
        return text
    return json.dumps({**data, "wall_ms": wall_ms})
