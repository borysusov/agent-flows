"""What the night-flow tests share: the package, and a night's parts, records and fake issues
built for a test. The fakes of its outside world live beside it: fake_github.py (GitHub),
fake_launch.py (the clock and claude -p) and fake_repo.py (a real git repo)."""

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import types
import uuid
from pathlib import Path
from unittest import mock

# no test reaches a real remote: git, and every git it starts, may use local paths only, so a
# push or branch delete that runs outside its test's repo fails at once instead of using the
# owner's credentials on a real repo
os.environ["GIT_ALLOW_PROTOCOL"] = "file"

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "night-flow"  # what the tests test
BIN = PLUGIN / "bin"  # the launcher and the nightflow package


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


sys.path.insert(0, str(BIN))  # the tests live outside the plugin: tests/night-flow/
import nightflow as nf  # noqa: E402
from fake_github import FakeGitHub  # noqa: E402


def night_of(
    repo="o/r", date="2026-12-06", default="main", cap=nf.CAP, sources=None, methods=None, **cfg
):
    """A NightOf: the night of `repo` on `date`, `cfg` its settings over the defaults, every
    one from the defaults unless `sources` says, merging by any method unless `methods`."""
    return nf.NightOf(
        repo,
        date,
        f"night/{date}",
        default,
        cap,
        {**nf.DEFAULTS, **cfg},
        sources or dict.fromkeys(nf.DEFAULTS, "default"),
        nf.MergeMethods(list(methods or nf.MERGE_METHODS)),
    )


def own_mark(repo="o/app", date="2026-12-06"):
    """A fake night's RUN_MARK prefix, its own: a night's cleanup stops every process whose mark
    starts with its own, so two test runs at once (or a test and what an earlier one left)
    must not share one, nor have one that starts with a real night's mark_of(repo, date)."""
    return nf.mark_of(f"{repo}-{uuid.uuid4().hex[:8]}", date)


def parts(state=None, results=None, github=None, launch=None, view=None, **of):
    """The parts of a night (a night_of(**of): of "o/r" on 2026-12-06 by default) as
    build_parts() makes them, with `view` (else one that prints plain lines), `github` (else a
    FakeGitHub) and `launch` (else the real claude -p): no network. `state`: its folder (else a
    new one), whose results.json the records read unless `results` are given. A namespace, so a
    test may keep its own fields on it."""
    folder = nf.NightFolder(state or Path(tempfile.mkdtemp()) / "2026-12-06")
    folder.runs.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    if results is None:
        tickets = nf.Tickets.read(folder.results, lock)
    else:
        tickets = nf.Tickets(results, folder.results, lock)
    view = view or nf.View(live=False)
    with mock.patch.object(nf.night, "mark_of", own_mark):
        built = nf.build_parts(
            night_of(**of), folder, view, tickets, github or FakeGitHub(), launch
        )
    return types.SimpleNamespace(**built._asdict())


def night(continued=None, **kw):
    """A Night of parts(**kw): for what only the whole night does (Ctrl+C, a crash, its run)."""
    return nf.Night(parts(**kw), continued)


def agent_runs_night(launch=None, view=None):
    """An AgentRuns built on its own: a new night folder, empty ticket records, `view` (else
    a mock) and `launch` (else the real claude -p). A namespace of the agent_runs, its `tickets`,
    `folder` and `view`, its log lines (`lines`) and `stopping` (set it for Ctrl+C)."""
    folder = nf.NightFolder(Path(tempfile.mkdtemp()) / "2026-12-06")
    folder.runs.mkdir(parents=True)
    lock = threading.Lock()
    k = types.SimpleNamespace(folder=folder, view=view or mock.MagicMock(), lines=[])
    k.tickets, k.stopping = nf.Tickets({}, folder.results, lock), False
    k.say = nf.Say(k.view, folder, lock)
    k.say.log = lambda msg, terminal=True, kind=None: k.lines.append(msg)
    of = nf.AgentRunsOf(dict(nf.DEFAULTS), lock, lambda: k.stopping, own_mark())
    k.agent_runs = nf.AgentRuns(k.say, k.view, folder, k.tickets, of, launch)
    return k


def logged(n):
    """Night parts `n` whose log lines go to n.lines (and nowhere else), each one's kind to
    n.kinds; return the list."""
    n.lines, n.kinds = [], {}

    def log(msg, terminal=True, kind=None):
        n.lines.append(msg)
        n.kinds[msg] = kind

    n.say.log = log
    return n.lines


def issue(
    n,
    lane=None,
    blocked_by=(),
    assignees=(),
    has_branch=False,
    state="OPEN",
    label=True,
    spec=False,
    sub_issues=0,
    solo=False,
):
    labels = (
        (["night-flow:tonight"] if label else [])
        + ([f"lane:{lane}"] if lane else [])
        + (["spec"] if spec else [])
        + (["night-flow:solo"] if solo else [])
    )
    return nf.Candidate(
        number=n,
        title=f"t{n}",
        state=state,
        labels=tuple(labels),
        assignees=tuple(assignees),
        blockers=tuple(b for b, s in blocked_by if s != "CLOSED"),
        has_branch=has_branch,
        sub_issues=sub_issues,
    )


def issue_json(n, assignees=(), **kw):
    """Ticket `n` as `gh issue view --json READY_FIELDS` gives it: issue(n, **kw)'s fields."""
    c = issue(n, **kw)
    return {
        "number": c.number,
        "title": c.title,
        "state": c.state,
        "labels": [{"name": x} for x in c.labels],
        "assignees": [{"login": a} for a in assignees],
        "blockedBy": {"nodes": [{"number": b, "state": "OPEN"} for b in c.blockers]},
        "subIssuesSummary": {"total": c.sub_issues},
    }


def queue_night(tickets, cfg=None, sources=None, **kw):
    """Night parts that run `tickets` through their queue with cap 1: each ticket a fake build
    that merges after 0.2 s, the review a time stamp, every outside step (preflight,
    protection, branch state) a no-op, and no log. `cfg`: its settings, all of them."""
    github = FakeGitHub(default=[])  # an empty queue, no PRs, no runs
    n = parts(cap=1, github=github, sources=sources, **kw, **(cfg or {}))
    n.say.log = lambda msg, terminal=True, kind=None: None
    n.opener.preflight = lambda: None
    n.opener.known_failures = lambda: None
    n.cleanup.retry_cut_off = lambda: None  # Resume tests it, with no real git or GitHub
    n.opener.protection = lambda: None  # BranchProtection tests it
    n.end_report.branch_state = lambda tickets: None  # NightBranch tests it
    n.opener.open = lambda: {"started": "x", "tickets": tickets}
    n.started, n.reviewed = {}, []
    results = n.tickets.data

    def candidates(ts):
        return [issue(t) for t in ts if str(t) not in results and t not in n.queue.running]

    def build_ticket(i):
        n.started[i.number] = time.time()
        time.sleep(0.2)
        results[str(i.number)] = {"status": "merged"}

    n.queue.candidates, n.flow.ticket = candidates, build_ticket
    n.flow.night_review = lambda: n.reviewed.append(time.time())
    return n


def pr_ticket(pr, number=None):
    """The Ticket of a test's PR `pr`: what the CI wait takes."""
    return nf.Ticket(number, Path("."), None, pr)


def fix_night(cap=nf.CAP, **kw):
    """Night parts with no log, for a ticket's or the night's flow."""
    n = parts(cap=cap, **kw)
    n.say.log = lambda msg, *a, **k: None
    return n


def night_state(results=None, log=None, runs=None, snapshot=None, fix=None):
    """A night's folder from fake records, written as the night writes them. `log(at)`, if
    given, writes night.log: at("22:00:00") is a NightLog whose lines carry that time."""
    state = Path(tempfile.mkdtemp()) / "2026-12-06"
    folder = nf.NightFolder(state)
    folder.runs.mkdir(parents=True)
    nf.write_json(folder.results, results or {})
    folder.log.write_text("")
    if log:
        log(lambda time: nf.NightLog(lambda msg, kind=None: nf.append(folder.log, time, msg, kind)))
    tickets = sorted(int(k) for k in results or {} if k != "_night")
    folder.write_snapshot(snapshot or {"tickets": tickets})
    for i, (name, data) in enumerate((runs or {}).items()):
        f = folder.runs / name
        f.write_text(json.dumps(data))
        os.utime(f, (1000 + i, 1000 + i))  # oldest first, in the order given
    if fix:
        folder.write_fix(fix)
    return state


def merged_now(n, number, **fields):
    """A fake ticket that starts and merges at once, through the night's ticket record."""
    n.tickets.start(number, **fields)
    n.tickets.merged(number)


def agent_night(tickets=(1,), **kw):
    """A queue_night whose tickets each run one build agent through the night's agent_runs, then
    merge; its log lines go to n.lines. `kw`: as queue_night() takes them."""
    n = queue_night(list(tickets), **kw)
    logged(n)
    n.wt = Path(tempfile.mkdtemp())

    def build_ticket(i):
        n.agent_runs.ask(nf.Ticket(i.number, n.wt, None, None), "x", "build")
        merged_now(n, i.number)

    n.flow.ticket = build_ticket
    return n


def merge(n, ticket, tests=(), fixes=None):
    """Take `ticket`'s branch to merged on night parts `n` (MergeFlow.run), with a PR titled "t"
    and `fixes` (else a new TicketFixes on the night's settings). Return (its PR, the reason it
    stopped or None)."""
    fixes, opened = fixes or nf.TicketFixes.of(n.of.cfg), []
    try:
        pr = n.flow.merging.run(ticket, nf.PrDraft("t", "b", opened.append), tests, fixes)
    except nf.TicketStop as e:
        return (opened or [None])[-1], nf.reason_of(e)
    return pr, None


def raised(call):
    """The Reason of the TicketStop `call()` raises, or None when it raises none."""
    try:
        call()
    except nf.TicketStop as e:
        return nf.reason_of(e)
    return None


def ticket_on(n, issue):
    """Run ticket `issue` on night parts `n` as its queue thread does: an ending stops it."""
    try:
        n.flow.ticket(issue)
    except Exception as e:
        n.queue.stop(issue.number, e)


def night_stops(state, github=None):
    """A NightStops of its own on the night folder `state`, its records read from there, its
    lines in night.log only, on `github` (else a FakeGitHub)."""
    folder, lock = nf.NightFolder(state), threading.Lock()
    tickets = nf.Tickets.read(folder.results, lock)
    say = nf.Say(mock.Mock(), folder, lock)
    return nf.NightStops(say, tickets, github or FakeGitHub(), "night/2026-12-06", lock)


def stopped_on(reason, title="a"):
    """Stop ticket #1 with `reason` through the night's own stop_ticket(), in a fresh state folder,
    and return the morning report."""
    state = night_state({"1": {"title": title, "status": "running"}})
    night_stops(state).stop_ticket(1, reason)
    return nf.render_report(state)


def bare(prompt):
    """An agent's prompt without the rules every night agent gets (#208)."""
    return prompt.replace("\n\n" + nf.NIGHT_RULES, "")


PR = "https://github.com/o/app/pull/"


def fake_board(others=(), stops=()):
    """A night with a ticket in each state, listed out of order."""
    S, T = nf.Doing, nf.BoardTicket
    tickets = (
        T(12, "Fix totals", "stopped", took=540, cost=0.8, reason="agent says question:\nWhich?"),
        T(16, "Weekly goals", "queued"),
        T(
            14,
            "Search",
            "running",
            tags=("sonnet", "tests-off"),
            cost=1.2,
            started=100.0,
            done=(
                ("running setup", 41),
                ("checking the test agent's work", 2),
                ("test agent running", 220),
            ),
            doing=S("code agent running", 655.0),
        ),
        T(11, "Login page", "merged", pr=PR + "31", took=840, cost=2.1),
        T(15, "Dark mode", "waiting", wait=S("waiting for a lane (lane:ui)", 300.0)),
        T(
            17,
            "Export",
            "running",
            pr=PR + "41",
            started=0.0,
            doing=S("merging PR 41", 690.0),
        ),
    )
    return nf.Board(
        "o/app",
        "2026-12-06",
        2,
        "claude-opus-5-5",
        took=2580,
        cost=4.1,
        total=6,
        tickets=tickets,
        others=others,
        stops=stops,
    )


def gaps_of(report):
    """The Gaps section: {heading: its text}."""
    section = report[report.index("## Gaps") :]
    parts = section.split("\n### ")[1:]
    return {p.split("\n", 1)[0].split(". ", 1)[1]: p for p in parts}


def most_at_once(cap):
    """The most tickets in flight at once in a fake night of 5 tickets, each in its own
    lane, run with `cap`."""
    n = queue_night([1, 2, 3, 4, 5])
    n.queue.cap = cap
    results = n.tickets.data
    n.queue.candidates = lambda ts: [
        issue(t, f"l{t}") for t in ts if str(t) not in results and t not in n.queue.running
    ]
    seen = []

    def build_ticket(i):
        with n.tickets.lock:
            seen.append(len(n.queue.running))
        time.sleep(0.1)
        results[str(i.number)] = {"status": "merged"}

    n.flow.ticket = build_ticket
    with (
        mock.patch.object(nf.night_queue, "POLL", 0.01),
        mock.patch.object(nf.end_report, "render_report", lambda state: ""),
    ):
        n.flow.run()
    return max(seen)
