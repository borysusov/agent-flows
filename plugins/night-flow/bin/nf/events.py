"""The night's events: one JSON line each in events.jsonl, and one plain line on the terminal."""

import datetime
import json

EVENTS = "events.jsonl"


class Events:
    """The events of the night whose folder is `folder`; `say` prints a line."""

    def __init__(self, folder, say=print):
        self.path, self.say = folder / EVENTS, say

    def log(self, ticket, event, **facts):
        """Record `event` of `ticket` (its number, or "night") with its `facts`."""
        at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(self.path, "a") as f:
            f.write(json.dumps({"at": at, "ticket": ticket, "event": event, **facts}) + "\n")
        who = "night" if ticket == "night" else f"#{ticket}"
        said = "; ".join(f"{k} {v}" for k, v in facts.items())
        self.say(f"{at[11:19]} {who} {event}" + (f": {said}" if said else ""))


def read(folder):
    """The night's events, oldest first."""
    path = folder / EVENTS
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
