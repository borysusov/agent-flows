"""The tests' adapter behind the night's gateway (nf.outside): `gh` goes to a FakeWorld,
`git` to the real adapter and git over a real bare origin, and `claude` to an agent function such as
FakeTeam, which does its job in the ticket's real worktree with the environment it was given."""

import collections
import json
import shutil
import tempfile
import types
import uuid
from pathlib import Path

import fake_faults as ff
from fake_night import world_of
from fake_team import FakeTeam
from fakes import FakeClock
from nf import night, outside

# one agent run, read back from its command line: the ticket's number, its worktree, the
# prompt, its agent's `kind` in FakeTeam, the schema, the model, the
# environment the run got, its budget, and the handoff files it found ({name: text})
Asked = collections.namedtuple("Asked", "ticket worktree prompt kind schema model env budget files")

KINDS = {
    "tests": "tests",
    "ticket": "build",
    "ticket-review": "ticket-review",
    "review-fix": "review-fix",
    "ci-fix": "ci-fix",
    "rebase": "rebase",
    "review": "night-review",
    "fix": "night-fix",
}


def refused(result, status=None, **more):
    """What claude -p 2.1.351 prints for a run the API refused, or that never reached it: exit 1,
    `result` its message, `status` the API's HTTP status (None: no answer), and a new session id
    each time (trimmed; the shape of a real signed-out run)."""
    data = {"type": "result", "subtype": "success", "is_error": True, "result": result}
    data.update(api_error_status=status, total_cost_usd=0, session_id=str(uuid.uuid4()), **more)
    return 1, json.dumps(data)


class Stalled(Exception):
    """An agent of a fake team that never answers: its run goes on to its time limit."""


class FakeOutside:
    """run(cmd, cwd, input, env) -> (exit code, stdout, stderr), as nf.outside's real adapter.
    `world` answers gh; `team(asked)` answers each claude -p with its structured answer;
    `signed_in`: what `claude auth status` says; `refusals`: (exit code, stdout) the next
    agent runs get instead of running, such as a usage limit; `refuse`: one every agent run
    from now on gets, as a function. `asked`: each agent run, in
    order. `faults`: git's failures (fail()). `clock`: the night's FakeClock, which the
    world's faults read too."""

    def __init__(self, world, team=None, clock=None):
        self.world, self.team = world, team or FakeTeam()
        self.signed_in, self.asked, self.refusals, self.faults = True, [], [], []
        self.refuse = None
        self.clock = clock or FakeClock()
        world.clock = self.clock.now

    def fail(self, match, error, **kw):
        """A git command line that starts with `match` fails with `error`, as fake_faults.Fault
        says (with `lands`, git did it first). Return the Fault."""
        fault = ff.Fault(match, error, **kw)
        self.faults.append(fault)
        return fault

    def runs(self, kind):
        """The agent runs of `kind` so far, in order."""
        return [a for a in self.asked if a.kind == kind]

    def kinds(self):
        """The kind of each agent run so far, in order."""
        return [a.kind for a in self.asked]

    def __call__(self, cmd, cwd=None, input=None, env=None, limit=None):
        if cmd[0] == "gh":
            r = self.world.run(cmd[1:])
            return r.returncode, r.stdout, r.stderr
        if cmd[0] == "claude":
            return self.claude(cmd, cwd, env, limit)
        fault = next((f for f in self.faults if f.hits(cmd, self.clock.now())), None)
        if fault and not fault.lands:
            return 1, "", fault.error
        code, out, err = outside.run_process(cmd, cwd=cwd, input=input, env=env, limit=limit)
        return (1, out, fault.error) if fault else (code, out, err)

    def claude(self, cmd, cwd, env, limit):
        if cmd[1:3] == ["auth", "status"]:
            return 0 if self.signed_in else 1, json.dumps({"loggedIn": self.signed_in}), ""
        if not self.signed_in:
            return *refused("Not logged in · Please run /login", api_error="no_credential"), ""
        if self.refuse:
            return *self.refuse(), ""
        if self.refusals:
            code, out = self.refusals.pop(0)
            return code, out, ""
        prompt = cmd[cmd.index("-p") + 1]
        skill, n = prompt.split()[0].split(":")[1], prompt.split()[1]
        schema = json.loads(cmd[cmd.index("--json-schema") + 1])
        model = cmd[cmd.index("--model") + 1]
        budget = float(cmd[cmd.index("--max-budget-usd") + 1])
        n = int(n) if n.isdigit() else "night"  # the night's steps run on "night"
        folder = Path(cwd) / ".night-flow"
        files = {p.name: p.read_text() for p in folder.iterdir()} if folder.exists() else {}
        asked = Asked(n, Path(cwd), prompt, KINDS[skill], schema, model, env, budget, files)
        self.asked.append(asked)
        try:
            answer = self.team(asked)
        except Stalled:
            self.clock.at += limit
            return 124, "", f"\nnight-flow stopped it: no answer in {limit} seconds"
        return 0, json.dumps({"structured_output": answer, "total_cost_usd": 0.1}), ""


def ticket_prs(world):
    """The tickets' PRs in `world`, oldest first: not the night's own (its fix, its night PR)."""
    return sorted(
        (p for p in world.prs.values() if p["head"].startswith("ticket/")),
        key=lambda p: p["number"],
    )


def night_v2(test, tickets=(1,), team=None, setup=None, files=None, config=None, shown=None):
    """A whole night on a FakeWorld over a real clone with `tickets` queued;
    `setup(world, clone, fake)` changes the world first; `files` ({path: text}) join the repo
    the night starts from; `config` is the repo's config.json. Return a namespace: the exit
    `code`, `world`, `fake` (the FakeOutside), `report`, `lines` (what the night printed),
    `folder`, `clock` (its FakeClock, which the gateway's waits and the world's faults run
    on), `home`, `top` (the clone) and `gate` (a gateway to the same world). With `shown`, a
    live screen (nf.screen.Screen), the night says its lines and its events to it instead."""
    root, top, world = world_of(test, tickets, files)
    fake = FakeOutside(world, team)
    if setup:
        setup(world, top, fake)
    home = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, home, ignore_errors=True)
    if config is not None:
        mine = home / ".night-flow" / world.repo.replace("/", "-")
        mine.mkdir(parents=True)
        (mine / "config.json").write_text(json.dumps(config))
    lines = []
    clock = fake.clock
    gate = outside.Outside(fake, now=clock.now, sleep=clock.sleep)
    say, see = (shown.say, shown.see) if shown else (lines.append, None)
    code = night.start(gate, top, ("2026-12-21", home), say, see=see)
    folders = sorted((home / ".night-flow").glob("*/v2-*"))
    folder = folders[-1] if folders else None
    done = folder and (folder / "report.md").exists()
    report = (folder / "report.md").read_text() if done else ""
    return types.SimpleNamespace(
        code=code,
        world=world,
        fake=fake,
        report=report,
        lines=lines,
        folder=folder,
        root=root,
        clock=clock,
        home=home,
        top=top,
        gate=gate,
    )
