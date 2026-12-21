"""report.md, from the night's events: what merged into the night branch and what stopped."""

from . import events

REPORT = "report.md"


def ticket_line(n, evs):
    """One line for ticket `n` from its events: merged with its PR, or stopped with its words."""
    title = next((e["title"] for e in evs if e["event"] == "started"), "")
    last = evs[-1]
    if last["event"] == "merged":
        return f"- #{n} {title}: merged, {last['pr']}"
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
    stops = [e["words"] for e in evs if e["ticket"] == "night" and e["event"] == "stopped"]
    lines += [f"The night stopped: {w}" for w in stops]
    if not tickets and not stops:
        lines.append("No ticket was queued.")
    return "\n".join(lines) + "\n"


def write(folder):
    """Write the night's report.md from its events; return its text."""
    out = text(events.read(folder))
    (folder / REPORT).write_text(out)
    return out
