"""The board's picture: what each ticket is doing, drawn as rows (board.py says when)."""

import collections
import contextlib
import os
import re
import shutil
import sys
import threading

from . import process
from .core import MODEL_SONNET, NIGHT, SOLO, TESTS_OFF, VIEW_EVERY
from .night_log import WAITING_FOR_CI, doing_line
from .text import pr_number, step_name, usd
from .tickets import BY_YOU

# what a ticket is doing on the board, or waits for, and since when (a clock() time)
Doing = collections.namedtuple("Doing", "text since")


def on_tty(out):
    """A terminal that can redraw lines in place, not a pipe or a file."""
    return out.isatty() and os.environ.get("TERM", "dumb") != "dumb"


def view_lines(agents, current, waits, now):
    """One line per ticket: its running Agent, else its Doing in `current`, else what it waits
    for in the queue in `waits` (both {key: Doing}). A key is a ticket number, "night" (the
    review and its fix) or "queue" (the loop between tickets). Tickets in number order, then
    the others. Times in seconds, from clock()."""
    doing = {**waits, **current}
    for a in sorted(agents, key=lambda a: a.start):
        doing[a.ticket] = Doing(f"{step_name(a.ticket, a.kind)} agent running", a.start)
    keys = sorted(doing, key=lambda k: (0, k, "") if isinstance(k, int) else (1, 0, k))
    return [doing_line(k, doing[k].text, now - doing[k].since) for k in keys]


class View:
    """What each ticket is doing now and since when, and the terminal it shows on. A ticket's
    thread works inside owner(n), so what it is doing and waits for goes to that ticket. On a terminal the
    live view takes the whole screen, under the log lines, and is redrawn in place. Piped to
    a file: plain lines only."""

    def __init__(self, live=None, style=None):
        self.live = on_tty(sys.stdout) if live is None else live
        self.fancy = self.live  # a terminal at the start: the summary box at the end
        self.style = style or term_style(os.environ)
        self.lock = threading.Lock()
        self.current = {}  # key -> Doing: what it is doing now
        self.waits = {}  # ticket number -> Doing: ready, but not started yet
        self.history = {}  # key -> [(text, seconds)]: what it finished
        self.tags = {}  # ticket number -> its labels as the view shows them
        self.started = {}  # key -> clock() its thread started
        self.took = {}  # key -> seconds its thread ran
        self.costs = {}  # key -> dollars its agent runs cost
        self.notes = {}  # key -> [(text, warn)]: what happened to it, for the board (#103)
        self.warnings = []  # the night's own warnings, under the board's header
        self.since = process.clock()  # the view's start, for the night's time
        self.thread = threading.local()  # .key: whose Doing this thread sets
        self.drawn = []  # the board's rows on the terminal now
        self.full = False  # the board has the terminal's alternate screen
        self.early = []  # lines printed before the board showed: at its top
        self.later = []  # lines printed since: the latest show above the board

    @contextlib.contextmanager
    def owner(self, key):
        """What this thread does goes to `key` (a ticket number, or "night"); when the block ends,
        so does its line."""
        was = self.key()
        self.thread.key = key
        with self.lock:
            self.started[key] = process.clock()
        try:
            yield
        finally:
            with self.lock:
                self.current.pop(key, None)
                self.took[key] = process.clock() - self.started[key]
            self.thread.key = was

    def key(self):
        return getattr(self.thread, "key", "queue")

    def doing(self, text):
        """This thread's ticket now does `text`; the same text again keeps its time."""
        key = self.key()
        with self.lock:
            old = self.current.get(key)
            if old is None or old.text != text:
                if old is not None:
                    self.history.setdefault(key, []).append((old.text, process.clock() - old.since))
                self.current[key] = Doing(text, process.clock())

    def done(self):
        with self.lock:
            self.current.pop(self.key(), None)

    @contextlib.contextmanager
    def waiting(self, text):
        """A wait inside a Doing, e.g. a GitHub rate limit; after it, the Doing and its time
        come back."""
        key = self.key()
        with self.lock:
            was = self.current.get(key)
            self.current[key] = Doing(text, process.clock())
        try:
            yield
        finally:
            with self.lock:
                if was:
                    self.current[key] = was
                else:
                    self.current.pop(key, None)

    def queue(self, waits):
        """The ready tickets not started, {number: text}; one still waiting keeps its time."""
        with self.lock:
            old = self.waits
            self.waits = {
                n: old[n] if n in old and old[n].text == text else Doing(text, process.clock())
                for n, text in waits.items()
            }

    def note(self, key, text, warn=False):
        """Something that happened to a ticket (or the night's review): a fix try, findings,
        a warning. The board shows the latest under it."""
        with self.lock:
            self.notes.setdefault(key, []).append((text, warn))

    def warn(self, text):
        """A warning about the whole night, shown under the board's header."""
        with self.lock:
            if text not in self.warnings:
                self.warnings.append(text)

    def spend(self, key, dollars):
        """An agent run of `key` cost `dollars`."""
        with self.lock:
            self.costs[key] = self.costs.get(key, 0) + usd(dollars)

    def lines(self, agents):
        with self.lock:
            return view_lines(agents, self.current, self.waits, process.clock())

    def board(self, head, snap, results, running, agents, stops):
        """The live view's state: head is (repo, date, cap, model, settings), settings the ones
        that aren't defaults, as settings_short() gives them; snap the night's snapshot (or None
        before it is read); results, running and agents as the Night holds them."""
        *head, settings = head
        with self.lock:
            current, waits = dict(self.current), dict(self.waits)
            history = {k: list(v) for k, v in self.history.items()}
            tags, started, took = dict(self.tags), dict(self.started), dict(self.took)
            costs = dict(self.costs)
            notes = {k: tuple(v) for k, v in self.notes.items()}
            warnings = tuple(self.warnings)
        for a in sorted(agents, key=lambda a: a.start):
            current[a.ticket] = Doing(f"{step_name(a.ticket, a.kind)} agent running", a.start)
        snap = snap or {}
        night = results.get(NIGHT, {})
        tickets = []
        for n in snap.get("tickets", []):
            r = results.get(str(n), {})
            status = r.get("status")
            if status in ("merged", "stopped"):
                state = status
            elif n in running or n in current:
                state = "running"
            elif n in waits:
                state = "waiting"
            elif status == "running":
                state = "unfinished"  # an earlier start of this night lost it
            else:
                state = "queued"
            tickets.append(
                BoardTicket(
                    n,
                    r.get("title") or snap.get("titles", {}).get(str(n), ""),
                    state,
                    tags=tuple(tags.get(n, ())),
                    doing=current.get(n),
                    done=tuple(history.get(n, ())),
                    wait=waits.get(n),
                    reason=r.get("reason"),
                    pr=r.get("pr"),
                    started=started.get(n),
                    took=took.get(n),
                    cost=costs.get(n),
                    notes=notes.get(n, ()),
                    why=wont_run(night.get("notReady", {}).get(str(n)), results)
                    if state == "queued"
                    else None,
                )
            )
        others = tuple((k, current[k]) for k in ("night", "queue") if k in current)
        return Board(
            *head,
            took=process.clock() - self.since,
            cost=sum(costs.values()),
            total=len(tickets),
            tickets=tuple(tickets),
            others=others,
            stops=tuple(stops),
            settings=settings,
            warnings=warnings,
        )

    def print(self, text):
        """A line (or lines) above the live view. Before the board shows they go to the
        terminal as they come, and stay at the top of the board; once it shows, the latest
        show under them."""
        with self.lock:
            if not self.live:
                sys.stdout.write(text + "\n")
            elif self.full:
                self.later += text.split("\n")
                self._draw()
            else:
                self.early += text.split("\n")
                sys.stdout.write(text + "\n")
            sys.stdout.flush()

    def draw(self, rows):
        """Redraw the live view: these rows (board_rows() keeps them under the terminal's
        height). The first draw takes the terminal's alternate screen, as a full-screen app
        does (#245); close() gives the old screen back."""
        with self.lock:
            if not self.live:
                return
            if not self.full:
                self.full = True
                sys.stdout.write("\x1b[?1049h")
            self.drawn = rows
            self._draw()
            sys.stdout.flush()

    def close(self):
        """Leave the board's screen for the old one, as it was; from now on, plain lines
        only, below the old output."""
        with self.lock:
            if self.full:
                sys.stdout.write("\x1b[?1049l")
            self.live, self.full, self.drawn = False, False, []
            sys.stdout.flush()

    def _draw(self):
        # from the top: the lines above the board, then the board, each cut to the width (a
        # wrapped line would take two rows) and cleared to its end; one row stays free, or
        # the last newline would scroll the screen
        size = shutil.get_terminal_size()
        width = max(size.columns - 1, 20)
        room = max(size.lines - 1 - len(self.drawn), 0)
        early = self.early[:room]
        later = self.later[len(self.later) - (room - len(early)) :] if room > len(early) else []
        lines = [*early, *later, *self.drawn]
        sys.stdout.write("\x1b[H" + "".join(fit(x, width) + "\x1b[K\n" for x in lines) + "\x1b[J")


SGR = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}


SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"  # a frame per redraw while a ticket is doing something


# terminals known to show OSC 8 links, for ticket numbers and a running ticket's PR; elsewhere
# a PR's URL is printed as text. A done ticket's PR is always its full URL
LINK_TERMINALS = {"iTerm.app", "WezTerm", "vscode", "ghostty", "Hyper", "Tabby", "rio"}


ESCAPE = re.compile(r"(\x1b\[[0-9;]*m|\x1b\]8;;[^\x1b]*\x1b\\)")  # a colour, or a link's start/end


DONE_SHOWN = 4  # what a running ticket finished: the latest shown


TAGS = {MODEL_SONNET: "sonnet", TESTS_OFF: "tests-off", SOLO: "solo"}


SHORT_NAMES = (  # a Doing's text -> its short name in the view
    (re.compile(r"^((ticket|night) )?review agent running$"), "review"),
    (re.compile(r"^(\w+) agent running$"), r"\1"),
    (re.compile(r"^(\w+) agent running \((.*)\)$"), r"\1 \2"),
    (re.compile(r"^rebasing onto "), "rebase"),
    (re.compile(rf"^{WAITING_FOR_CI} .*"), "waiting for CI"),
    (re.compile(r"^merging PR .*"), "merging"),
    (re.compile(r"^setting up its worktree$"), "worktree"),
    (re.compile(r"^running setup$"), "setup"),
    (re.compile(r"^pushing.*"), "push"),
)


# a ticket in the live view; state: running, waiting, queued, merged, stopped or unfinished.
# doing and wait are Doings, done its finished (text, seconds), started a clock(), took seconds
# notes are (text, warn) from View.note; why is a queued ticket's reason it won't run tonight
BoardTicket = collections.namedtuple(
    "BoardTicket",
    "n title state tags doing done wait reason pr started took cost notes why",
    defaults=((), None, (), None, None, None, None, None, None, (), None),
)


Board = collections.namedtuple(
    "Board",
    "repo date cap model took cost total tickets others stops settings warnings",
    defaults=((), (), "", ()),
)


NOTES = 2  # a ticket's latest notes the board shows


REASON_LINES = 3  # a stop reason's lines on the board; the full reason is in report.md


def wont_run(why, results):
    """A queued ticket's reason it can't start (results.json's notReady), as the board says it:
    "won't run tonight: #12 stopped" for a blocker that stopped tonight. None: it may still."""
    if not why:
        return None
    blockers = re.findall(r"#(\d+)", why) if why.startswith("blocked by") else []
    stopped = [f"#{b}" for b in blockers if results.get(b, {}).get("status") == "stopped"]
    if stopped:
        return f"won't run tonight: {', '.join(stopped)} stopped"
    if blockers:
        return why  # a blocker still running or queued: it may run later tonight
    return f"won't run tonight: {why}"


def wrap(text, width, lines=REASON_LINES, more=" … (full reason in report.md)"):
    """`text` on one line per `width` characters, at most `lines`, words kept whole where
    they fit; a longer text ends with `more`."""
    words, out, line = " ".join(text.split()).split(" "), [], ""
    for word in words:
        w = word
        while len(w) > width:  # a word longer than a line (a URL): split it
            if line:
                out.append(line)
                line = ""
            out.append(w[:width])
            w = w[width:]
        if line and len(line) + 1 + len(w) > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}" if line else w
    if line:
        out.append(line)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][: max(width - len(more), 0)].rstrip() + more
    return out


class Style:
    """Colours and links for the live view, or plain text."""

    def __init__(self, color=False, links=False):
        self.color, self.links = color, links

    def __call__(self, text, *names):
        if not (self.color and names and text):
            return text
        return f"\x1b[{';'.join(SGR[x] for x in names)}m{text}\x1b[0m"

    def link(self, text, url, show_url=False):
        """`text` linking to `url`; with no link support, `text` alone, or the URL if show_url."""
        if self.links:
            return f"\x1b]8;;{url}\x1b\\{text}\x1b]8;;\x1b\\"
        return url if show_url else text


def term_style(env):
    """Colours unless NO_COLOR is set; links where the terminal is known to show them
    (NIGHT_FLOW_LINKS=1 or 0 decides instead)."""
    links = env.get("NIGHT_FLOW_LINKS")
    if links not in ("0", "1"):
        vte = env.get("VTE_VERSION", "")
        links = (
            env.get("TERM_PROGRAM") in LINK_TERMINALS
            or "KITTY_WINDOW_ID" in env
            or "WT_SESSION" in env
            or (vte.isdigit() and int(vte) >= 5000)
        )
    return Style(color=not env.get("NO_COLOR"), links=links in (True, "1"))


def visible(line):
    return ESCAPE.sub("", line)


def fit(line, width):
    """`line` cut to `width` visible characters, its colours and links closed."""
    if len(visible(line)) <= width:
        return line
    out, left = [], width - 1
    for part in ESCAPE.split(line):
        if ESCAPE.fullmatch(part):
            out.append(part)
        elif left > 0:
            out.append(part[:left])
            left -= len(part[:left])
    out.append("…")
    if "\x1b]8" in line:
        out.append("\x1b]8;;\x1b\\")
    if "\x1b[" in line:
        out.append("\x1b[0m")
    return "".join(out)


def timer(seconds):
    """A time on the board: "12s", "3m 05s", "1h 02m"."""
    s = int(max(seconds, 0))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {s % 3600 // 60:02d}m"


def short_name(text):
    for pattern, name in SHORT_NAMES:
        if pattern.search(text):
            return pattern.sub(name, text) if "\\" in name else name
    return text


BAR = (("merged", "█", "green"), ("stopped", "▓", "red"), ("running", "▒", "cyan"))


def progress_bar(counts, total, st, cells=20):
    """Merged █, stopped ▓, running ▒, the rest ░: each kind its share of `cells`."""
    out, used = "", 0
    for state, mark, color in BAR:
        k = min(round(cells * counts[state] / total), cells - used) if total else 0
        out += st(mark * k, color)
        used += k
    return out + st("░" * (cells - used), "dim")


def board_head(b, now, st, width=100):
    counts = collections.Counter(t.state for t in b.tickets)
    bar = progress_bar(counts, b.total, st)
    facts = [
        st(f"{counts['merged']}/{b.total} merged", "green", "bold"),
        st(f"{counts['running']} running", "cyan"),
    ]
    if counts["waiting"]:
        facts.append(st(f"{counts['waiting']} waiting", "yellow"))
    if counts["stopped"]:
        facts.append(st(f"{counts['stopped']} stopped", "red"))
    facts += [timer(b.took), f"${b.cost:.2f}"]
    rows = [
        st("night-flow", "bold")
        + st(f" · {b.repo} · night {b.date} · cap {b.cap} · {b.model}", "dim"),
        bar + "  " + " · ".join(facts),
    ]
    if b.settings:
        rows.insert(1, st(b.settings, "dim"))
    spin = SPIN[int(now / VIEW_EVERY) % len(SPIN)]
    for key, doing in b.others:
        rows.append(
            f"{st(spin, 'cyan')} {st(key, 'bold')}  {doing.text}  {st(timer(now - doing.since), 'dim')}"
        )
    rows += [st(f"! {w}", "yellow") for w in b.warnings]
    for s in b.stops:
        rows += [st(x, "red") for x in prefixed("✗ night stopped: ", s, width)]
    return rows


def prefixed(first, text, width, indent="  "):
    """`first` + `text` wrapped to `width`, the later lines indented: never cut off mid-word,
    at most REASON_LINES lines."""
    lines = wrap(first + text, max(width - len(indent), 20))
    return [lines[0], *(indent + x for x in lines[1:])]


def note_rows(t, st, width, warn_only=False):
    """A ticket's latest notes, one line each: a warning yellow with !, the rest dim."""
    notes = [x for x in t.notes if x[1]] if warn_only else list(t.notes)
    return [
        st(fit(f"    {'!' if warn else '·'} {text}", width), "yellow" if warn else "dim")
        for text, warn in notes[-NOTES:]
    ]


def ticket_rows(b, t, now, st, history=True, width=100):
    """One ticket's block: a line, and for a running one what it does and its latest notes, for a
    stopped one why in full and what happens next, for a queued one why it won't run."""
    num = st.link(f"#{t.n}", f"https://github.com/{b.repo}/issues/{t.n}")
    pr = st.link(f"PR #{pr_number(t.pr)}", t.pr, show_url=True) if t.pr else ""
    cost = f"${t.cost:.2f}" if t.cost else ""
    if t.state == "running":
        took = timer(now - t.started) if t.started is not None else ""
        meta = [x for x in (" · ".join(t.tags), pr, took, cost) if x]
        rows = [
            f"{st('▶', 'cyan', 'bold')} {num} {st(t.title, 'bold')}"
            + (f"  {st(' · '.join(meta), 'dim')}" if meta else "")
        ]
        if history:
            done = [d for d in t.done if not d[0].startswith("checking the ")][-DONE_SHOWN:]
            for text, took in done:
                rows.append(
                    f"    {st('✓', 'green')} {short_name(text):<28} {st(timer(took), 'dim')}"
                )
        if t.doing:
            spin = SPIN[int(now / VIEW_EVERY) % len(SPIN)]
            rows.append(
                f"    {st(spin, 'cyan')} {st(f'{short_name(t.doing.text):<28}', 'cyan')}"
                f" {timer(now - t.doing.since)}"
            )
        return rows + note_rows(t, st, width)
    if t.state == "waiting":
        wait = t.wait.text if t.wait else "waiting"
        since = f"  {st(timer(now - t.wait.since), 'dim')}" if t.wait else ""
        return [f"{st('◷', 'yellow')} {num} {t.title}  {st(wait, 'yellow')}{since}"]
    if t.state == "queued":
        if t.why:
            return [f"{st('⊘', 'red')} {num} {st(t.title, 'dim')}  {st(t.why, 'red')}"]
        return [st(f"· {num} {t.title}", "dim")]
    if t.state == "unfinished":
        return [
            f"{st('?', 'yellow')} {num} {t.title}  {st('left running by an earlier start', 'yellow')}"
        ]
    meta = " · ".join(x for x in (timer(t.took) if t.took is not None else "", cost) if x)
    # a done ticket's PR as its full URL, never an OSC 8 link: every terminal that makes URLs
    # clickable (Terminal.app with ⌘-click too) opens it. Before the title, so a line cut to the
    # terminal's width keeps it
    url = f"{t.pr}  " if t.pr else ""
    if t.state == "merged":
        line = f"{st('✓', 'green', 'bold')} {num} {url}{t.title}" + (
            f"  {st(meta, 'dim')}" if meta else ""
        )
        return [line, *note_rows(t, st, width, warn_only=True)]
    reason = " ".join((t.reason or "stopped").split())
    head = f"{st('✗', 'red', 'bold')} {num} {url}{t.title}" + (
        f"  {st(meta, 'dim')}" if meta else ""
    )
    why = [f"    {st(x, 'red')}" for x in wrap(reason, max(width - 4, 20))]
    nxt = (
        "next: /night-flow:morning"
        if reason == BY_YOU
        else "the next night redoes it from the start"
    )
    return [head, *why, f"    {st(nxt, 'dim')}"]


GROUPS = (("running",), ("waiting", "queued", "unfinished"), ("merged", "stopped"))


def board_rows(b, now, st, width, height=None):
    """The live view as rows: the header, then a block per ticket, grouped: running, then
    waiting and queued, then done. Over `height` rows, the running tickets drop what they
    finished, then the rows past it are counted."""

    def rows(history):
        out = board_head(b, now, st, width)
        for states in GROUPS:
            group = [t for t in b.tickets if t.state in states]
            done = "merged" in states  # done tickets in number order, merged or not
            group.sort(key=lambda t: (0 if done else states.index(t.state), t.n))
            if group:
                out.append("")
                for t in group:
                    out += ticket_rows(b, t, now, st, history, width)
        return out

    out = rows(True)
    if height and len(out) > height:
        out = rows(False)
    if height and len(out) > height:
        out = [*out[: height - 1], st(f"… and {len(out) - height + 1} more rows", "dim")]
    return [fit(r, width) for r in out]


FOLLOW_SHOWN = 5  # follow-ups in the end box; the report lists them all


def summary_box(b, report, st, width, branch=None, follow=()):
    """The end of the night in a box: merged and stopped, time and cost, each merged PR's URL,
    each stop with its reason (cut to one line here; in full in the report), whether the night
    branch is on the default branch yet (`branch`), the follow-ups agents found (`follow`, a
    few, the rest counted), the report."""
    counts = collections.Counter(t.state for t in b.tickets)
    left = b.total - counts["merged"] - counts["stopped"]
    done = sorted((t for t in b.tickets if t.state in ("merged", "stopped")), key=lambda t: t.n)
    lines = [
        f"{st('✓', 'green', 'bold')} {counts['merged']} merged   "
        f"{st('✗', 'red', 'bold')} {counts['stopped']} stopped   {left} not done",
        f"{timer(b.took)} · ${b.cost:.2f}",
        *(f"{st('✓', 'green')} #{t.n} {t.pr or t.title}" for t in done if t.state == "merged"),
        *(
            f"{st('✗', 'red')} #{t.n} {' '.join((t.reason or 'stopped').split())}"
            for t in done
            if t.state == "stopped"
        ),
        *(st(f"night stopped: {s}", "red") for s in b.stops),
        *([st(branch, "yellow" if "isn't" in branch else "green")] if branch else []),
        *(f"→ follow-up: {x}" for x in follow[:FOLLOW_SHOWN]),
        *(
            [f"→ and {len(follow) - FOLLOW_SHOWN} more follow-ups in the report"]
            if len(follow) > FOLLOW_SHOWN
            else []
        ),
        f"report: {report}",
    ]
    title = f" night {b.date} "
    inner = min(max(len(title) + 2, *(len(visible(x)) for x in lines)), max(width - 4, 20))
    lines = [fit(x, inner) for x in lines]
    return [
        st("╭─" + title + "─" * (inner + 1 - len(title)) + "╮", "dim"),
        *(st("│ ", "dim") + x + " " * (inner - len(visible(x))) + st(" │", "dim") for x in lines),
        st("╰" + "─" * (inner + 2) + "╯", "dim"),
    ]
