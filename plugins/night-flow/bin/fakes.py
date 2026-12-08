"""What the night-flow tests share: the package, patch_all, a bare Night and fake issues, a real git repo, a fake night folder, a fake GitHub, a fake clock and a fake launch."""

import collections
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


sys.path.insert(0, str(HERE))
import nightflow as nf  # noqa: E402

MODULES = [nf] + [m for k, m in sorted(sys.modules.items()) if k.startswith("nightflow.")]


class patch_all:
    """mock.patch.object for a name in every nightflow module that holds it: each module that
    imported the name has its own reference, so the script's one global is now several. Raises
    if no module has it."""

    def __init__(self, name, new=mock.DEFAULT, **kwargs):
        original = getattr(nf, name)
        self.holders = [m for m in MODULES if m.__dict__.get(name, self) is original]
        self.name, self.new, self.kwargs, self.patchers = name, new, kwargs, []

    def start(self):
        first = mock.patch.object(self.holders[0], self.name, self.new, **self.kwargs)
        value = first.start()
        rest = [mock.patch.object(m, self.name, value) for m in self.holders[1:]]
        for p in rest:
            p.start()
        self.patchers = [first, *rest]
        return value

    def stop(self):
        for p in reversed(self.patchers):
            p.stop()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


def bare_night():
    """A Night of "o/r" with its folder in a new temp home (no network); each test sets what
    else it needs. Its view prints plain lines, as when piped."""
    home = Path(tempfile.mkdtemp())
    sources = dict.fromkeys(nf.DEFAULTS, "default")  # where each of n.cfg's settings came from
    with mock.patch.object(nf.Path, "home", lambda: home):
        n = nf.Night("o/r", "2026-12-06", dict(nf.DEFAULTS), sources, list(nf.MERGE_METHODS))
    n.view = nf.View(live=False)
    n.github = nf.GitHub(log=lambda msg: n.log(msg, kind="github"))  # n.log: each test's own
    return n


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
    return {
        "number": n,
        "title": f"t{n}",
        "state": state,
        "labels": labels,
        "subIssuesSummary": {"total": sub_issues},
        "assignees": [{"login": a} for a in assignees],
        "has_branch": has_branch,
        "blockedBy": [{"number": b, "state": s} for b, s in blocked_by],
    }


def queue_night(tickets):
    """A bare Night that runs `tickets` through its queue: each ticket a fake build that
    merges after 0.2 s, the review a time stamp, every outside step (preflight, protection,
    branch state) a no-op."""
    n = bare_night()
    n.cfg, n.cap = dict(nf.DEFAULTS), 1
    n.state = Path(tempfile.mkdtemp())
    n.lock, n.queue.wake, n.queue.running, n.results, n.stops = (
        threading.Lock(),
        threading.Event(),
        {},
        {},
        [],
    )
    n.stopping = False
    n.log = lambda msg, terminal=True, kind=None: None
    n.preflight = lambda: None
    n.cleanup.retry_cut_off = lambda: None  # Resume tests it, with no real git or GitHub
    n.protection = lambda: None  # BranchProtection tests it
    n.branch_state = lambda: None  # NightBranch tests it
    n.open_night = lambda: {"started": "x", "tickets": tickets}
    n.started, n.reviewed = {}, []
    n.github = FakeGitHub(default=[])  # an empty queue, no PRs, no runs

    def candidates(ts):
        return [issue(t) for t in ts if str(t) not in n.results and t not in n.queue.running]

    def build_ticket(i):
        n.started[i["number"]] = time.time()
        time.sleep(0.2)
        n.results[str(i["number"])] = {"status": "merged"}

    n.queue.candidates, n.flow.ticket = candidates, build_ticket
    n.flow.night_review = lambda: n.reviewed.append(time.time())
    return n


def pr_ticket(pr, number=None):
    """The Ticket record of a test's PR `pr`: what the CI wait takes."""
    return nf.Ticket(number, Path("."), None, pr)


def git(*args, cwd):
    return subprocess.run(
        ["git", "-c", "core.editor=true", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo, files, msg):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git("add", "-A", cwd=repo)
    git("commit", "-qm", msg, cwd=repo)


def fix_night(cap=nf.CAP, **cfg):
    n = bare_night()
    n.cfg, n.cap = {**nf.DEFAULTS, **cfg}, cap
    n.date, n.base = "2026-12-06", "night/2026-12-06"
    n.log = lambda msg, *a, **k: None
    n.state = Path(tempfile.mkdtemp())
    return n


def identity(test):
    """A git author and committer for a test that commits: a CI runner has none (macOS git
    makes one up, so such a test passes there without)."""
    who = {
        f"GIT_{r}_{k}": v
        for r in ("AUTHOR", "COMMITTER")
        for k, v in (("NAME", "t"), ("EMAIL", "t@t"))
    }
    env = mock.patch.dict(os.environ, who)
    env.start()
    test.addCleanup(env.stop)


OLD_TEST = "it('caps the size', () => {\n  expect(size).toBeLessThan(500)\n})\n"


NEW_TEST = "it('sums', () => {\n  expect(sum(1, 2)).toBe(3)\n})\n"


def night_state(results=None, log=None, runs=None, snapshot=None, fix=None):
    """A night's folder from fake records, written as the night writes them. `log(at)`, if
    given, writes night.log: at("22:00:00") is a NightLog whose lines carry that time."""
    state = Path(tempfile.mkdtemp()) / "2026-12-06"
    folder = nf.NightFolder(state)
    folder.runs.mkdir(parents=True)
    nf.write_json(folder.results, results or {})
    folder.log.write_text("")
    if log:
        log(lambda time: nf.NightLog(lambda msg, kind=None: folder.append(time, msg, kind)))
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


def agent_night(tickets=(1,)):
    """A queue_night whose tickets each run one build agent through the night's runner, then
    merge; its log lines go to n.lines."""
    n = queue_night(list(tickets))
    n.lines = []
    n.log = lambda msg, terminal=True, kind=None: n.lines.append(msg)
    (n.state / "runs").mkdir()
    n.wt = Path(tempfile.mkdtemp())

    def build_ticket(i):
        n.runner.ask(nf.Ticket(i["number"], n.wt, None, None), "x", "build")
        merged_now(n, i["number"])

    n.flow.ticket = build_ticket
    return n


def ticket_on(n, issue):
    """Run ticket `issue` on night `n` as its queue thread does: an ending stops it."""
    try:
        n.flow.ticket(issue)
    except Exception as e:
        n.queue.stop(issue["number"], e)


def stopped_on(n, reason, title="a"):
    """Stop ticket #1 of night `n` with `reason` through the script's own skip(), in a fresh
    state folder, and return the morning report."""
    n.state = night_state({"1": {"title": title, "status": "running"}})
    n.lock, n.results, n.stops = threading.Lock(), {"1": {"title": title}}, []
    n.log = nf.Night.log.__get__(n)
    n.view = mock.Mock()
    n.github = FakeGitHub()
    n.skip(1, reason)
    return nf.render_report(n.state)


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
                ("checking the tests agent's work", 2),
                ("tests agent running", 220),
            ),
            doing=S("build agent running", 655.0),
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


CI = {"workflows": [{"path": ".github/workflows/ci.yml"}]}


# what claude -p 2.1 printed for `--max-budget-usd 0.0001` (trimmed): exit 1, no structured_output
BUDGET = {
    "type": "result",
    "subtype": "error_max_budget_usd",
    "is_error": True,
    "terminal_reason": "budget_exhausted",
    "errors": ["Reached maximum budget ($0.0001)"],
    "total_cost_usd": 0.0079602,
}


DONE_OUT = {"structured_output": {"status": "done", "message": "ok"}, "total_cost_usd": 0.1}


# a usage-limit refusal, in the shape claude -p 2.1 documents: api_error and rate_limit_info
def limited(reset, text="You've hit your session limit · resets 5am"):
    return {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "result": text,
        "api_error": "usage_limit_reached",
        "api_error_params": {"rate_limit_info": {"status": "rejected", "resetsAt": reset}},
    }


def gaps_of(report):
    """The Gaps section: {heading: its text}."""
    section = report[report.index("## Gaps") :]
    parts = section.split("\n### ")[1:]
    return {p.split("\n", 1)[0].split(". ", 1)[1]: p for p in parts}


def most_at_once(cap):
    """The most tickets in flight at once in a fake night of 5 tickets, each in its own
    lane, run with `cap`."""
    n = queue_night([1, 2, 3, 4, 5])
    n.cap = cap
    n.queue.candidates = lambda ts: [
        issue(t, f"l{t}") for t in ts if str(t) not in n.results and t not in n.queue.running
    ]
    seen = []

    def build_ticket(i):
        with n.lock:
            seen.append(len(n.queue.running))
        time.sleep(0.1)
        n.results[str(i["number"])] = {"status": "merged"}

    n.flow.ticket = build_ticket
    with (
        patch_all("POLL", 0.01),
        patch_all("render_report", lambda state: ""),
    ):
        n.run()
    return max(seen)


class FakeGitHub:
    """GitHub in memory, the other adapter of nf.GitHub's seam, with no hooks. A call gets the
    answer of the longest key its arguments start with ("pr view 7" before "pr view"), else
    `default`. An answer is what `json` returns, and `gh` its text; an exception is raised; a
    function is called with the args and answers in turn (see in_turn). `calls`: the args of
    every call, in order; `once`: of those sent without retry (a merge, a comment)."""

    def __init__(self, answers=(), default=None):
        self.answers, self.default = dict(answers), default
        self.calls, self.once = [], []

    def gh(self, *args, retry=True):
        line = " ".join(map(str, args))
        self.calls.append(args)
        if not retry:
            self.once.append(args)
        keys = [k for k in self.answers if line.startswith(k)]
        answer = self.answers[max(keys, key=len)] if keys else self.default
        if callable(answer):
            answer = answer(args)
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return ""
        return answer if isinstance(answer, str) else json.dumps(answer)

    def json(self, *args):
        return json.loads(self.gh(*args) or "null")

    def quiet(self, *args, retry=True):
        try:
            return self.gh(*args, retry=retry)
        except RuntimeError:
            return ""

    def sent(self, prefix):
        """The args of each call that starts with `prefix`, such as "pr merge" or "issue
        comment 7"."""
        return [c for c in self.calls if " ".join(map(str, c)).startswith(prefix)]


def in_turn(*answers):
    """An answer that is each of `answers` in turn, one per call, then the last one again."""
    left = list(answers)

    def answer(args):
        return left.pop(0) if len(left) > 1 else left[0]

    return answer


class FakeClock:
    """The clock a wait runs on, in memory: now() is seconds from `start`, and sleep() jumps
    it on at once. `slept`: each sleep, in order."""

    def __init__(self, start=0.0):
        self.at, self.slept = start, []

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.at += seconds


# one run the fake launch was asked for, read back from its command line: the ticket's number,
# the worktree, the agent's prompt, its step's run name, its answer schema and the model
Asked = collections.namedtuple("Asked", "ticket worktree prompt kind schema model")


def claude_out(data, code=None):
    """What claude -p prints for `data` (a JSON object): exit 0 with a structured answer, else 1."""
    if code is None:
        code = 0 if "structured_output" in data else 1
    return nf.Ran(json.dumps(data), "", code)


CRASH = nf.Ran("oops", "connection reset", 1)  # not JSON: claude -p crashed, or the network went


class FakeLaunch:
    """claude -p in memory, the other adapter of the agent run's launch. Each run answers the
    next of `answers`, the last one again once they run out (a plain done with none): a dict
    is the agent's structured answer, a Ran what claude -p printed (see claude_out), an
    exception is raised, and a function is called with the run's Asked and answers in turn.
    `calls`: each run's Asked, in order; `agents`: none ever runs as a process."""

    def __init__(self, *answers):
        self.answers = list(answers) or [{"status": "done", "message": "ok"}]
        self.calls, self.agents = [], {}

    def __call__(self, cmd, wt):
        argv = cmd.argv
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        model = argv[argv.index("--model") + 1]
        asked = Asked(cmd.ticket, wt, argv[2], cmd.kind, schema, model)
        self.calls.append(asked)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = answer(asked)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, nf.Ran):
            return answer
        return claude_out({"structured_output": answer, "total_cost_usd": 0.1})


def fake_agents(n, *answers):
    """Night `n`'s agents run on a FakeLaunch of `answers` (see there), their run files in its
    night folder; return the launch."""
    n.folder.runs.mkdir(parents=True, exist_ok=True)
    n.runner.launch = FakeLaunch(*answers)
    return n.runner.launch
