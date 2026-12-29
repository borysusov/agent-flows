"""report.md, from the night's events, which is also the night PR's body: whether the owner can
merge the night PR (why not, first), every ticket of tonight's queue with its words and notes,
the night review and its fix, the follow-ups, the cost, and the issues the night PR closes."""

import re

from . import events
from .github import TONIGHT
from .quiet import quiet

REPORT = "report.md"
ENDS = ("merged", "stopped", "not started")  # the events that say how a ticket ended
OVER = ("stopped", "ended")  # the night's own events after which nothing runs
MAX_BODY = 60_000  # characters of a PR body, under GitHub's 65,536
LABEL_OFF, LABEL_KEPT = "label off", "label kept"  # an ended ticket's night label: gone, or not
NOTED = {"decision": "Decision", "by hand": "Check by hand", "partial": "Partial"}
FOLLOW_UP = "follow-up"
AGAIN = "review again"  # the event of `night-flow review`, which runs the night's end again


def gives_list(e):
    """Whether the agent run of event `e` gave the ticket's list: it answered notes, and not
    follow-ups alone, which are no part of the list."""
    notes = e.get("notes")
    return notes is not None and (not notes or any(x["kind"] in NOTED for x in notes))


def current(evs):
    """A ticket's one list of notes for the owner: the last one an agent run in its events `evs`
    gave since the ticket last started; a run that gave none leaves it as it was."""
    since = max((i for i, e in enumerate(evs) if e["event"] == "started"), default=0)
    lists = [e["notes"] for e in evs[since:] if gives_list(e)]
    return [x for x in lists[-1] if x["kind"] in NOTED] if lists else []


def listed(notes):
    """`notes` as the next agent reads them: one line each, its kind first."""
    return "".join(f"- {x['kind']}: {' '.join(x['text'].split())}\n" for x in notes)


def left(evs):
    """The findings the fix agents in `evs` (a ticket's, or the night's) left unfixed, since
    the ticket or the night fix last started: a later fix agent given the same finding has the
    last word on it."""
    first = ("started", "night fix agent done")
    since = max((i for i, e in enumerate(evs) if e["event"] in first), default=0)
    found = []
    for e in evs[since:]:
        if "left" in e:
            found = [x for x in found if x["finding"] not in e.get("findings", ())] + e["left"]
    return found


def left_lines(found):
    """The findings `found` left unfixed, one line each with the fix agent's reason."""
    return [f"- Left unfixed: {one_line(x['finding'])}: {one_line(x['why'])}" for x in found]


def one_line(words):
    return " ".join((words or "").split())


def has(evs, kind):
    """Whether a ticket's current list has a note of `kind`."""
    return any(x["kind"] == kind for x in current(evs))


def end_of(evs):
    """A ticket's end event, or its last: a later event, a marking's say, adds no end."""
    ends = [e for e in evs if e["event"] in ENDS]
    return ends[-1] if ends else evs[-1]


def label_lines(evs):
    """What the owner does about the night's label GitHub wouldn't take off a ticket that
    ended, from its events."""
    label = [e for e in evs if e["event"] in (LABEL_OFF, LABEL_KEPT)]
    if not label or label[-1]["event"] == LABEL_OFF:
        return []
    said = " ".join(label[-1]["words"].split())
    again = "so the next night may start it again: take the label off by hand"
    return [f"  - Still labelled {TONIGHT}, {again}. GitHub said: {said}"]


def ticket_lines(n, evs, over):
    """Ticket `n`'s lines from its events: how it ended, and its label when it is still on."""
    return [*end_lines(n, evs, over), *label_lines(evs)]


def end_lines(n, evs, over):
    """How ticket `n` ended: merged with its PR, the code agent's words, its notes and the
    findings left unfixed; stopped with its words; or not started with why, which is waiting
    for one queued while the night isn't `over`."""
    title = next((e["title"] for e in evs if "title" in e), "")
    last = end_of(evs)
    if last["event"] == "merged":
        said = [e["words"] for e in evs if e["event"] == "code agent done" and e.get("words")]
        line = f"- #{n} {title}: merged, {last['pr']}" + (f": {said[-1]}" if said else "")
        kept = [*note_lines(evs), *left_lines(left(evs))]
        return [line.split("\n")[0], *(f"  {x}" for x in kept)]
    if last["event"] == "queued":
        return [f"- #{n} {title}: " + ("not started: the night stopped" if over else "waiting")]
    if last["event"] == "not started":
        return [f"- #{n} {title}: not started: {last['why']}"]
    if last["event"] == "stopped":
        return [f"- #{n} {title}: stopped: {one_line(last['words'])}"]
    return [f"- #{n} {title}: {last['event']}"]


def topic(note):
    """A follow-up's topic as two of them compare: case, spacing and end punctuation aside."""
    return re.sub(r"\s+", " ", note.get("topic") or note["text"]).strip(" .,;:!?").lower()


def follow_up_lines(evs, who=""):
    """The follow-ups the agent runs in `evs` gave, once per topic, each said to be `who`'s."""
    seen, lines = set(), []
    for note in (x for e in evs for x in e.get("notes") or []):
        if note["kind"] != FOLLOW_UP or topic(note) in seen:
            continue
        seen.add(topic(note))
        what = f"{note['topic']}: {note['text']}" if note.get("topic") else note["text"]
        lines.append(f"- {one_line(what)}" + (f" ({who})" if who else ""))
    return lines


def follow_ups(by, merged, night):
    """The follow-ups of the merged tickets and of the night's own steps, once per ticket and
    topic; a stopped ticket's stay on that ticket."""
    mine = [line for n in merged for line in follow_up_lines(by[n], f"#{n}")]
    return [*mine, *follow_up_lines(night, "the night")]


def said(night, event):
    """The night's last `event`, or None."""
    return next((e for e in reversed(night) if e["event"] == event), None)


def over(night):
    """The night's event after which nothing runs, in its events `night` since a resume, or
    None while it goes on."""
    since = max((i for i, e in enumerate(night) if e["event"] == "resumed"), default=-1)
    return next((e for e in night[since + 1 :] if e["event"] in OVER), None)


def stops(night):
    """The words the night itself stopped with, in its events `night`, since a resume."""
    since = max((i for i, e in enumerate(night) if e["event"] == "resumed"), default=-1)
    return [e["words"] for e in night[since + 1 :] if e["event"] == "stopped"]


def why_not(night, merged):
    """Why the owner can't merge the night PR yet, from the events of the night's end (its last
    run: an early stop before it is no reason) and those of its `merged` tickets ({number:
    events}): each reason."""
    why = [f"the night stopped: {w}" for w in stops(night)]
    if not merged:
        return [*why, "no ticket merged, so there is nothing to merge"]
    stopped = said(night, "night review stopped")
    if said(night, "night review agent question"):
        why.append("the night review asks you, above")
    elif stopped:
        why.append(f"the night review stopped: {stopped['words']}")
    fix = said(night, "night fix stopped")
    if fix:
        why.append(f"the night fix stopped: {fix['words']}; the findings below are not fixed")
    ci = said(night, "night PR stopped")
    if ci:
        why.append(f"CI on the night PR stopped: {ci['words']}")
    elif not said(night, "night PR green"):
        why.append("CI on the night PR hasn't passed")
    unfixed = [("", x) for x in left(night)]
    unfixed += [(f" (#{n})", x) for n, evs in merged.items() for x in left(evs)]
    ask = "a finding left unfixed needs your decision"
    return why + [f"{ask}{whose}: {one_line(x['finding'])}" for whose, x in unfixed]


def can_merge(night, merged, by_hand):
    why = why_not(night, merged)
    if why:
        return "No: " + one_line("; ".join(why)) + "."
    ok = "CI is green on the night PR, and the night review left nothing to fix."
    return f"Yes, after your checks by hand below: {ok}" if by_hand else f"Yes: {ok}"


def note_lines(evs):
    """The current list of notes in `evs` (a ticket's, or the night's), one line each."""
    return [f"- {NOTED[x['kind']]}: {one_line(x['text'])}" for x in current(evs)]


def review_lines(night, notes):
    """What the night review found and what came of it: the night fix, the night PR's CI fixes,
    the lines `notes` of the night's own notes, and the findings left unfixed."""
    review = said(night, "night review agent done")
    if not review and not said(night, "night review stopped"):
        return []
    found = (review or {}).get("findings") or []
    lines = ["## The night review", ""]
    if review:
        lines.append(f"It found {len(found)}:" if found else "The night review found nothing.")
        lines += [f"{i}. {' '.join(f.split())}" for i, f in enumerate(found, 1)]
    for event, say in (
        ("night review stopped", "The night review stopped: {words}"),
        ("night fix merged", "The night fix merged: {pr}"),
        ("night fix stopped", "The night fix stopped: {words}"),
        ("CI fix on the night PR merged", "CI fix on the night PR merged: {pr}"),
    ):
        lines += [one_line(say.format(**e)) for e in night if e["event"] == event]
    return [*lines, *notes, *left_lines(left(night)), ""]


def merged_tickets(evs):
    """The tickets the night's events `evs` show merged, in queue order."""
    by = events.by_ticket(evs)
    return [n for n in by if n != "night" and end_of(by[n])["event"] == "merged"]


def parts(evs):
    """report.md as (its text, the lines that close or name each merged ticket's issue)."""
    by = events.by_ticket(evs)
    night, merged = by.pop("night", []), merged_tickets(evs)
    again = max((i for i, e in enumerate(night) if e["event"] == AGAIN), default=0)
    end = night[again:]  # the night's end: its last run, when `review` ran it again
    by_hand = any(has(evs, "by hand") for evs in [night, *(by[n] for n in merged)])
    lines = ["# night-flow night", ""]
    opened, pr = said(night, "opened"), said(night, "night PR opened")
    if opened:
        lines += [f"Night branch: `{opened['branch']}` on {opened['repo']}.", ""]
    if pr:
        lines += [f"Night PR: {pr['pr']}", ""]
    asks = said(end, "night review agent question")
    if asks:
        lines += ["## Your decision", "", f"The night review asks: {asks['words']}", ""]
    can = can_merge(end, {n: by[n] for n in merged}, by_hand)
    lines += ["## Can you merge?", "", can, ""]
    lines += ["## Tickets", ""]
    ended = over(night)
    lines += [line for n, mine in by.items() for line in ticket_lines(n, mine, ended)]
    stopped = [f"The night stopped: {w}" for w in stops(night)]
    lines += stopped
    if not by and not stopped:
        lines.append("No ticket was queued.")
    lines += ["", *review_lines(end, note_lines(night))]
    follow = follow_ups(by, merged, night)
    if follow:
        lines += ["## Follow-ups", "", *follow, ""]
    lines.append(f"Cost: ${sum(e.get('cost') or 0 for e in evs):.2f}")
    closes = [f"{'Part of' if has(by[n], 'partial') else 'Closes'} #{n}" for n in merged]
    return "\n".join(map(quiet, lines)) + "\n", closes


def cut(text, why="the whole report is report.md"):
    """`text` cut to fit a PR body, at a line if it has one, saying so and `why`."""
    if len(text) <= MAX_BODY:
        return text
    fits = text[:MAX_BODY]
    return (fits.rpartition("\n")[0] or fits) + f"\n\n(cut: {why})\n"


def text(evs, body=False):
    """report.md from the night's events `evs`; with `body`, cut to fit a PR body."""
    main, closes = parts(evs)
    return (cut(main) if body else main) + ("\n" + "\n".join(closes) + "\n" if closes else "")


def write(folder):
    """Write the night's report.md from its events; return its text."""
    out = text(events.read(folder))
    (folder / REPORT).write_text(out, encoding="utf-8", errors="replace")
    return out


def body(folder):
    """The night PR's body: report.md as its events give it now, cut to fit."""
    return text(events.read(folder), body=True)
