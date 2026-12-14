"""A whole fake night, from its open to its report: a real clone of a bare origin, a FakeWorld
behind the real nf.GitHub, the FakeTeam as its agents, and a clock each thread runs on alone."""

import contextlib
import io
import threading
import time
import types
from unittest import mock

from fake_launch import FakeLaunch
from fake_repo import cloned
from fake_team import FakeTeam
from fake_world import FakeWorld, behind_gh
from fakes import nf, parts

CI = (
    "name: CI\non: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
    "    steps:\n      - run: npm test\n"
)
BASE = {
    "README.md": "# app\n",
    "src/app.js": "export const app = 1\n",
    ".github/workflows/ci.yml": CI,
}


def ticket_body(n):
    return f"Make t{n}.\n\n## Acceptance criteria\n\n- [ ] `t{n}()` returns {n}\n"


class ThreadClock:
    """The clock the night's waits run on: each thread's sleeps move only its own time, at
    once, so one ticket's long CI wait never runs out another's. shared() is GitHub's time,
    which every sleep moves: a Retry-After window ends for everyone at once."""

    def __init__(self):
        self.local, self.lock, self.total = threading.local(), threading.Lock(), 0.0

    def now(self):
        return getattr(self.local, "at", 0.0)

    def shared(self):
        return self.total

    def sleep(self, seconds):
        self.local.at = self.now() + seconds
        with self.lock:
            self.total += seconds
        time.sleep(0.001)  # let the other threads run


def patched(test, target, name, value):
    p = mock.patch.object(target, name, value)
    p.start()
    test.addCleanup(p.stop)


def world_of(test, tickets, files=None):
    """(root, the clone, its FakeWorld) for `test`: `tickets` open with the night's label."""
    root, origin, top = cloned(test, {**BASE, **(files or {})}, push=("main",), name="app")
    world = FakeWorld(origin)
    world.labels.update({nf.TONIGHT: "night-flow", nf.STOP_LABEL: "night-flow"})
    for n in tickets:
        world.issue(n, f"Ticket {n}", ticket_body(n), labels=[nf.TONIGHT])
    return root, top, world


def whole_night(test, tickets=(1, 2, 3), cap=2, setup=None, team=None, files=None, **cfg):
    """Run a whole night of `tickets` with `cap` on a FakeWorld over a repo of BASE and
    `files`; `setup(world, clone)` switches its failure modes on before the night opens, and
    `cfg` are its settings. The preflight is its own tests'.
    Return a namespace: its exit code, its `world`, results (`tickets`), `report`, `lines`,
    what it printed (`out`)."""
    root, top, world = world_of(test, tickets, files)
    if setup:
        setup(world, top)
    behind_gh(test, world)
    clock = ThreadClock()
    world.clock = clock.shared
    patched(test, nf.process, "clock", clock.now)
    patched(test, nf.process, "pause", clock.sleep)
    patched(test, nf.night_queue, "POLL", 0.01)
    lines = []
    github = nf.GitHub(log=lines.append)
    n = parts(
        state=root / "state" / "2026-12-06",
        repo=world.repo,
        cap=cap,
        github=github,
        launch=FakeLaunch(team or FakeTeam()),
        **cfg,
    )
    n.say.log = lambda msg, terminal=True, kind=None: lines.append(msg)
    n.opener.preflight = lambda: None
    out = io.StringIO()  # what the night prints: on a fancy view, the end box
    with contextlib.redirect_stdout(out):
        code = nf.Night(n).run()
    report = n.folder.report.read_text() if n.folder.report.exists() else ""
    return types.SimpleNamespace(
        code=code,
        world=world,
        tickets=n.tickets.data,
        report=report,
        lines=lines,
        parts=n,
        out=out.getvalue(),
    )


def statuses(night):
    """{ticket: its status} after the night."""
    return {int(k): v.get("status") for k, v in night.tickets.items() if k.isdigit()}
