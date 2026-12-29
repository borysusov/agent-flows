"""A night's folder: the night's id in its name, and the night's events, one JSON line each in
events.jsonl and one plain line on the terminal, read back as plain lists."""

import datetime
import json

EVENTS = "events.jsonl"
V2 = "v2-"  # what a night's folder has before the night's id
ENDS = ("merged", "stopped", "not started")  # the events that say how a ticket ended
OVER = ("stopped", "ended")  # the night's own events after which nothing runs


def folder_of(nights, night_id):
    """The folder of the night `night_id` in `nights`, the repo's."""
    return nights / f"{V2}{night_id}"


def id_of(folder):
    """The id of the night in `folder`: its date, then -2 and up for a later one that day."""
    return folder.name[len(V2) :]


def all_in(nights):
    """The folder of each night in `nights`, the repo's, oldest first."""
    return sorted(nights.glob(f"{V2}*"), key=lambda f: (id_of(f)[:10], int(id_of(f)[11:] or 1)))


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


def read(folder, ticket=None):
    """The night's events, oldest first; given `ticket` (a number, or "night"), its alone."""
    path = folder / EVENTS
    if not path.exists():
        return []
    evs = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [e for e in evs if ticket in (None, e["ticket"])]


def last(evs, *names):
    """The last of the events `evs` named one of `names`, or None."""
    return next((e for e in reversed(evs) if e["event"] in names), None)


def since(evs, *names):
    """The events `evs` from the last one named one of `names` on, itself included; all of
    them when none is."""
    at = max((i for i, e in enumerate(evs) if e["event"] in names), default=0)
    return evs[at:]


def end_of(evs):
    """A ticket's end event, or its last: a later event, a marking's say, adds no end."""
    return last(evs, *ENDS) or evs[-1]


def merged(evs):
    """The tickets the night's events `evs` show merged, in queue order."""
    by = by_ticket(evs)
    return [n for n in by if n != "night" and end_of(by[n])["event"] == "merged"]


def over(night):
    """The night's event after which nothing runs, in its events `night` since a resume, or
    None while it goes on."""
    return next((e for e in since(night, "resumed") if e["event"] in OVER), None)
