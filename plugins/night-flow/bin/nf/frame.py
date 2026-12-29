"""What the live screen shows at a moment: its lines, from the night's events alone."""

import datetime

from .events import by_ticket
from .report import ENDS, end_of, over

# text is in the terminal's own color, which every theme makes readable, and what runs is bold;
# not gray, white or dim: each is near its background on some common dark or light theme
BOLD, GREEN, RED_TEXT, OFF = "\x1b[1m", "\x1b[32m", "\x1b[31m", "\x1b[0m"
STOP, TO = "\u00d7", "\u2013"  # a stopped ticket's sign, a times sign; the en dash of a fold
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
WIDTH = 80  # the widest a frame gets, on a wider terminal
BAR = 26  # the progress bar's cells
RECENT = 3  # the latest events the frame shows
CHAIN = ("tests", "code", "review", "fix", "CI", "merge")  # a ticket's steps, in order
NIGHT_CHAIN = ("night review", "fix", "night PR", "CI")  # the night's end, in order
FIXED = ("review fix done", "CI fix agent done", "rebase agent done")  # a ticket's fixes

# what a ticket is doing after each of its events: its step, and a line on what that step does
AFTER = {
    "started": ("tests", lambda e: "the test agent writes the ticket's tests"),
    "tests written": ("code", lambda e: "the code agent builds the ticket"),
    "code agent done": ("review", lambda e: "the ticket review agent reads the change"),
    "review fix done": ("review", lambda e: "the ticket review agent reads the fix"),
    "pushed": ("CI", lambda e: f"waiting for CI on {e['head']}"),
    "CI re-run": ("CI", lambda e: f"CI re-runs {e['checks']}"),
    "CI red": ("fix", lambda e: f"the CI fix agent fixes {e['checks']}"),
    "CI fix agent done": ("review", lambda e: "the ticket review agent reads the CI fix"),
    "rebase agent done": ("review", lambda e: "the ticket review agent reads the rebase"),
    "CI green": ("merge", lambda e: f"merging the PR at {e['head']}"),
}
# what the night's end is doing after each of the night's events, as AFTER
NIGHT_AFTER = {
    "night review stopped": ("night PR", lambda e: "opening the night PR"),
    "night fix agent done": ("fix", lambda e: "landing the night fix"),
    "night fix merged": ("night PR", lambda e: "opening the night PR"),
    "night fix stopped": ("night PR", lambda e: "opening the night PR"),
    "night PR opened": ("CI", lambda e: "waiting for CI on the night PR"),
    "night PR red": ("fix", lambda e: f"a CI fix agent fixes {e['checks']}"),
    "CI fix on the night PR merged": ("CI", lambda e: "waiting for CI on the night PR"),
    "night PR green": ("CI", lambda e: "writing the report"),
}


def after(e):
    """The step and its line after event `e`, for the events whose facts decide it. The night
    fix lands as a ticket does, and all of that is the night's one step."""
    if e["ticket"] == "night" and e["event"] in ("reviewed", "rebased"):
        return None
    if e["event"] == "reviewed":
        if e.get("found"):
            return "fix", "the review fix agent fixes the review's findings"
        return "CI", "pushing the branch"
    if e["event"] == "rebased" and e.get("conflicts") is not None:
        if e["conflicts"]:
            return "fix", "the rebase agent resolves conflicts in " + ", ".join(e["conflicts"])
        return "CI", f"rebased onto {e['onto']}, pushing"
    if e["event"] == "night review agent done":
        if e.get("findings"):
            return "fix", f"the night fix agent fixes {len(e['findings'])} findings"
        return "night PR", "opening the night PR"
    return None


def doing(evs, table, first):
    """The step `evs` (a ticket's, or the night's) show running, and its line."""
    now = first
    for e in evs:
        if e["event"] in table:
            step, line = table[e["event"]]
            now = step, line(e)
        now = after(e) or now
    return now


def at(e):
    """Event `e`'s time, in seconds since the epoch."""
    when = datetime.datetime.strptime(e["at"], "%Y-%m-%dT%H:%M:%SZ")
    return when.replace(tzinfo=datetime.timezone.utc).timestamp()


def clock(seconds):
    """The local time `seconds` since the epoch, as HH:MM."""
    return datetime.datetime.fromtimestamp(seconds).strftime("%H:%M")


def took(seconds, fine=False):
    """`seconds` as 40s, 8m (9m 12s when `fine`) or 1h 42m."""
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s" if fine else f"{s // 60}m"
    return f"{s // 3600}h {s % 3600 // 60:02d}m"


def short(words):
    """A stop's words as one short line: their first line, without its colon."""
    lines = (words or "").strip().splitlines() or [""]
    return lines[0].rstrip(":").strip()


def cut(words, room):
    return words if len(words) <= room else words[: max(0, room - 1)] + "…"


def row(left, right, width, style=""):
    """One line of `width`: `left` and, at its right edge, `right`; `left` cut to fit."""
    if not right:
        return f"{style}{cut(left, width)}{OFF}"
    right = cut(right, width - 24)
    left = cut(left, width - len(right) - 2)
    return f"{style}{left}{' ' * (width - len(left) - len(right))}{right}{OFF}"


def mark(sign, sign_color, line):
    """A ticket's `line` (from row) with its first non-space character, `sign`, colored."""
    lead = line.index(sign)
    return line[:lead] + sign_color + sign + OFF + line[lead + 1 :]


class Night:
    """The night as its events `evs` show it: its tickets, by queue order, and its own events."""

    def __init__(self, evs):
        self.by = by_ticket(evs)
        self.mine = self.by.pop("night", [])
        self.titles = {e["ticket"]: e["title"] for e in evs if e["event"] == "queued"}
        self.over = over(self.mine)
        self.repo = next((e["repo"] for e in self.mine if e["event"] == "opened"), "")
        self.cost = sum(e.get("cost") or 0 for e in evs)
        self.recent = [e for e in evs if e["event"] != "queued"][-RECENT:]

    def state(self, n):
        """Ticket `n`'s state: merged, stopped, not started, running, cut off or waiting."""
        mine = self.by.get(n, [])
        ends = [e["event"] for e in mine if e["event"] in ENDS]
        if ends:
            return ends[-1]
        if any(e["event"] == "started" for e in mine):
            return "cut off" if self.over else "running"
        return "not started" if self.over else "waiting"

    def of(self, state):
        return [n for n in self.titles if self.state(n) == state]

    def counts(self, spin):
        found = [(f"{GREEN}✓", "merged"), (f"{RED_TEXT}{STOP}", "stopped"), ("-", "not started")]
        found += [(f"{BOLD}{spin}", "running"), ("·", "cut off"), ("·", "waiting")]
        said = [f"{sign}{OFF} {len(self.of(s))} {s}" for sign, s in found if self.of(s)]
        return "  " + "   ".join(said)

    def since(self, n):
        """Ticket `n`'s events since it last started."""
        mine = self.by.get(n, [])
        last = max((i for i, e in enumerate(mine) if e["event"] == "started"), default=0)
        return mine[last:]

    def started(self, n):
        return at(self.since(n)[0])

    def ticket(self, n, now, spin, width):
        """Ticket `n`'s line in the tickets section."""
        mine, state = self.by.get(n, []), self.state(n)
        left = f"  {{}} #{n} {self.titles[n]}"
        if state == "merged":
            cost = sum(e.get("cost") or 0 for e in mine)
            right = f"{took(at(end_of(mine)) - self.started(n))} · ${cost:.2f}"
            return mark("✓", GREEN, row(left.format("✓"), right, width))
        if state == "stopped":
            stop = [e for e in mine if e["event"] == "stopped"][-1]
            return mark(STOP, RED_TEXT, row(left.format(STOP), short(stop["words"]), width))
        if state == "not started":
            why = [e["why"] for e in mine if e["event"] == "not started"] or ["the night stopped"]
            return row(left.format("-"), f"not started: {short(why[-1])}", width)
        if state == "running":
            step, _ = doing(mine, AFTER, ("tests", ""))
            return row(left.format(spin), step, width, BOLD)
        return row(left.format("·"), "cut off" if state == "cut off" else "", width)


def folded(night, budget):
    """The tickets the tickets section shows in `budget` lines, in queue order: a ticket's
    number, or a (sign, numbers) fold of the waiting ones, then of the earliest ended ones."""
    queue = list(night.titles)
    if len(queue) <= budget:
        return queue
    waiting = [n for n in queue if night.state(n) == "waiting"]
    ended = [n for n in queue if n not in waiting]
    room = budget - (1 if waiting else 0)
    if len(ended) > room:
        keep = max(0, room - 1)
        ended = [("…", ended[: len(ended) - keep]), *ended[len(ended) - keep :]]
    room = budget - len(ended) - 1
    if len(waiting) > room + 1:
        waiting = [*waiting[:room], ("·", waiting[room:])]
    return ended + waiting


def fold_line(sign, ns, width):
    what = "more waiting" if sign == "·" else "earlier ended"
    return row(f"  {sign} #{ns[0]}{TO}{ns[-1]} {len(ns)} {what}", "", width)


def recent_line(e, width):
    who = "night" if e["ticket"] == "night" else f"#{e['ticket']}"
    words = e.get("words") or e.get("why")
    if words:
        detail = f": {short(words)}"
    elif e.get("pr"):
        detail = f", PR #{str(e['pr']).rstrip('/').split('/')[-1]}"
    elif e.get("commits") is not None:
        detail = f", {e['commits']} commits"
    elif e.get("found") is not None:
        detail = f", {e['found']} findings"
    else:
        detail = f": {e['checks']}" if e.get("checks") else ""
    return row(f"  {clock(at(e))}  {who} {e['event']}{detail}", "", width)


def chain(steps, step, fixed, spin):
    """The steps as a chain: the ones done ticked, the one running spun, the rest plain."""
    here = steps.index(step)
    said = []
    for i, name in enumerate(steps):
        if i == here:
            said.append(f"{BOLD}{spin} {name}{OFF}")
        elif i < here and (name != "fix" or fixed):
            said.append(f"✓ {name}")
        else:
            said.append(name)
    return "  " + " → ".join(said)


def pr_of(evs):
    prs = [e["pr"] for e in evs if e.get("pr")]
    return f"PR #{prs[-1].rstrip('/').split('/')[-1]} · " if prs else ""


def running_now(night, n, now, spin, width):
    """Ticket `n`, running or next to start: its title and time, its steps, what it does, since
    it last started."""
    title = f"  #{n} {night.titles[n]}"
    if night.state(n) == "waiting":
        steps = chain(CHAIN, "tests", False, " ")
        return [row(title, "", width, BOLD), steps], f"checking #{n} can start"
    mine = night.since(n)
    step, line = doing(mine, AFTER, ("tests", ""))
    fixed = any(e["event"] in FIXED for e in mine)
    first = row(title, pr_of(mine) + took(now - night.started(n), fine=True), width, BOLD)
    return [first, chain(CHAIN, step, fixed, spin)], line


def end_now(night, spin, width):
    """The night's end, once its tickets ended: its steps and what it does."""
    first = ("night review", "the night review agent reads the night's tickets")
    step, line = doing(night.mine, NIGHT_AFTER, first)
    fixed = any(e["event"] == "night fix agent done" for e in night.mine)
    return [row("  the night's end", "", width, BOLD), chain(NIGHT_CHAIN, step, fixed, spin)], line


def now_section(night, now, spin, width):
    """What runs now: the start checks, the running ticket or the next one, the night's end,
    or how the night ended; a wait of the one failure rule says so."""
    if night.over:
        words = night.over.get("words")
        how = f"  the night {night.over['event']}" + (f": {short(words)}" if words else "")
        return [row(how, "", width)]
    if not night.titles and not night.mine:
        checks = f"  {spin} the start checks: gh, claude, the repo, its labels"
        return [row(checks, "", width, BOLD)]
    going = night.of("running") + night.of("waiting")
    if going:
        rows, line = running_now(night, going[0], now, spin, width)
    else:
        rows, line = end_now(night, spin, width)
    last = (night.mine or [{}])[-1]
    if last.get("event") == "waiting" and night.recent and night.recent[-1] is last:
        line = f"waiting {last['seconds']}s, then trying again: {short(last['words'])}"
    return [*rows, row(f"  {line}", "", width)]


def lines(evs, now, since, size):
    """The frame at `now` for a terminal of `size` (columns, rows), from the night's events
    `evs`; `since`: when the screen opened."""
    width, rows = min(size[0], WIDTH), size[1]
    night, spin = Night(evs), SPINNER[int(now * 10) % len(SPINNER)]
    right = f"{clock(now)} · {took(now - since)} · ${night.cost:.2f}"
    head = [row(f"night-flow  {night.repo}", right, width)]
    total = len(night.titles)
    done = sum(night.state(n) in ENDS for n in night.titles)
    fill = BAR * done // total if total else 0
    bar = f"  {'█' * fill}{'░' * (BAR - fill)}  {done} of {total} done"
    said = [row(bar, "", width), night.counts(spin)] if total else [row("  none yet", "", width)]
    progress = [row("progress", "", width), *said]
    now_rows = [row("now", "", width), *now_section(night, now, spin, width)]
    recent = [recent_line(e, width) for e in night.recent]
    foot = [row("ctrl+c stop · --resume to go on", "log: events.jsonl", width)]
    # the rows left for the tickets and the recent events, past their headings and the blanks
    room = rows - len(head) - len(progress) - len(now_rows) - len(foot) - 2 - 5
    keep = max(1, min(len(recent), room - len(night.titles)))
    recent = [row("recent", "", width), *recent[len(recent) - keep :]] if recent else []
    budget = room - keep if recent else room + 2  # no recent events: no heading, no blank
    shown = [
        fold_line(*n, width) if isinstance(n, tuple) else night.ticket(n, now, spin, width)
        for n in folded(night, max(1, budget))
    ]
    tickets = [row("tickets", "", width), *(shown or [row("  none queued", "", width)])]
    parts = [p for p in (head, progress, tickets, now_rows, recent, foot) if p]
    out = parts[0]
    for p in parts[1:]:
        out = [*out, "", *p]
    return out[:rows]


def summary(evs, now, since, width):
    """The lines left on the terminal once the screen closes: how the night ended, its
    tickets' counts and each stopped ticket's words; none before the night's first event."""
    if not evs:
        return []
    night = Night(evs)
    over = night.over or {"event": "cut off"}
    how = f"the night {over['event']}" + (f": {short(over['words'])}" if over.get("words") else "")
    right = f"{took(now - since)} · ${night.cost:.2f}"
    stops = [night.ticket(n, now, " ", width) for n in night.of("stopped")]
    return [row(f"night-flow  {night.repo}  {how}", right, width), night.counts(" "), *stops]
