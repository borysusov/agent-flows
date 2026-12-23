"""The night's events: one JSON line each in events.jsonl, and one plain line on the terminal."""

import datetime
import json

EVENTS = "events.jsonl"


class Events:
    """The events of the night whose folder is `folder`; `say` prints a line. Given `see`, a
    live screen's, each event goes to it instead of its line to `say`: first those the folder
    already holds, such as a resumed night's."""

    def __init__(self, folder, say=print, see=None):
        self.path, self.say, self.see = folder / EVENTS, say, see
        for event in read(folder) if see else ():
            see(event)

    def log(self, ticket, event, **facts):
        """Record `event` of `ticket` (its number, or "night") with its `facts`."""
        at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = {"at": at, "ticket": ticket, "event": event, **facts}
        with open(self.path, "a") as f:
            f.write(json.dumps(record) + "\n")
        if self.see:
            self.see(record)
            return
        who = "night" if ticket == "night" else f"#{ticket}"
        said = "; ".join(f"{k} {v}" for k, v in facts.items())
        self.say(f"{at[11:19]} {who} {event}" + (f": {said}" if said else ""))


def by_ticket(evs):
    """The events `evs` by ticket, each in order: {its number, or "night": its events}."""
    by = {}
    for e in evs:
        by.setdefault(e["ticket"], []).append(e)
    return by


def read(folder):
    """The night's events, oldest first."""
    path = folder / EVENTS
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
