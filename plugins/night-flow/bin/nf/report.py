"""report.md, from the night's events: every ticket of tonight's queue, merged, stopped or not
started, and why the night stopped if it did."""

from . import events

REPORT = "report.md"
ENDS = ("merged", "stopped", "not started")  # the events that say how a ticket ended


def ticket_line(n, evs):
    """One line for ticket `n` from its events: merged with its PR, stopped with its words, or
    not started with why."""
    title = next((e["title"] for e in evs if "title" in e), "")
    ends = [e for e in evs if e["event"] in ENDS]  # a later event, a marking's say, adds no end
    last = ends[-1] if ends else evs[-1]
    if last["event"] == "merged":
        return f"- #{n} {title}: merged, {last['pr']}"
    if last["event"] == "queued":
        return f"- #{n} {title}: not started: the night stopped"
    if last["event"] == "not started":
        return f"- #{n} {title}: not started: {last['why']}"
    if last["event"] == "stopped":
        return f"- #{n} {title}: stopped: {last['words']}"
    return f"- #{n} {title}: {last['event']}"


def text(evs):
    opened = next((e for e in evs if e["event"] == "opened"), None)
    lines = ["# night-flow night", ""]
    if opened:
        lines += [f"Night branch: `{opened['branch']}` on {opened['repo']}.", ""]
    tickets = []
    for e in evs:
        if e["ticket"] != "night" and e["ticket"] not in tickets:
            tickets.append(e["ticket"])
    lines += [ticket_line(n, [e for e in evs if e["ticket"] == n]) for n in tickets]
    night = [e for e in evs if e["ticket"] == "night"]
    since = max((i for i, e in enumerate(night) if e["event"] == "resumed"), default=-1)
    stops = [e["words"] for e in night[since + 1 :] if e["event"] == "stopped"]  # this run's
    lines += [f"The night stopped: {w}" for w in stops]
    if not tickets and not stops:
        lines.append("No ticket was queued.")
    return "\n".join(lines) + "\n"


def write(folder):
    """Write the night's report.md from its events; return its text."""
    out = text(events.read(folder))
    (folder / REPORT).write_text(out)
    return out
