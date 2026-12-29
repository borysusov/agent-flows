"""What every night-flow test starts from: the plugin's paths, its bin/ importable, and guards so
no test reaches a real remote, the real gh or the real claude. The fakes of a night's outside
world live beside it: fake_outside.py (the gateway's adapter and a whole night), fake_world.py
(GitHub), fake_team.py (the agents) and fake_repo.py (a real git repo)."""

import atexit
import datetime
import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

# no test reaches a real remote: git, and every git it starts, may use local paths only, so a
# push or branch delete that runs outside its test's repo fails at once instead of using the
# owner's credentials on a real repo
os.environ["GIT_ALLOW_PROTOCOL"] = "file"

# nor the real gh or claude, whatever it starts: stand-ins that refuse come first on PATH, so a
# night a test starts by mistake ends at its first call
STAND_INS = Path(tempfile.mkdtemp(prefix="night-flow-tests-"))
atexit.register(shutil.rmtree, STAND_INS, ignore_errors=True)
for tool in ("gh", "claude"):
    stand_in = STAND_INS / tool
    stand_in.write_text(f"#!/bin/sh\necho 'a test ran the real {tool}' >&2\nexit 4\n")
    stand_in.chmod(0o755)
os.environ["PATH"] = f"{STAND_INS}{os.pathsep}{os.environ['PATH']}"

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "night-flow"  # what the tests test
BIN = PLUGIN / "bin"  # the night-flow command and the nf package

sys.path.insert(0, str(BIN))  # the tests live outside the plugin: tests/night-flow/


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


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


T0 = 1_000_000.0  # when a hand-written night starts: the live screen tests' fake clock's start
# the facts of each event a test writes by hand, as a real night writes them, but for an agent
# run's optional `notes` (test_v2_briefs checks this against real nights)
FACTS = {
    "opened": "branch repo start",
    "queued": "title",
    "started": "",
    "not started": "why",
    "tests written": "commits",
    "code agent done": "words cost",
    "reviewed": "status found head findings cost",
    "review fix done": "findings left cost",
    "pushed": "branch head",
    "PR opened": "pr",
    "merged": "pr",
    "stopped": "words",
    "label off": "",
    "night review agent done": "findings cost",
    "night review agent question": "words cost",
    "night review stopped": "words",
    "night fix agent done": "left cost",
    "night fix stopped": "words",
    "night PR green": "head",
    "night PR stopped": "words",
    "waiting": "seconds words",
    "resumed": "",
    "review again": "",
    "ended": "",
}


def ev(ticket, event, after=0, **facts):
    """An event of `ticket` logged `after` seconds after T0, as Events.log writes it, with the
    facts a real night's has (FACTS)."""
    assert set(facts) - {"notes"} == set(FACTS[event].split()), (event, sorted(facts))
    when = datetime.datetime.fromtimestamp(T0 + after, datetime.timezone.utc)
    return {"at": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "ticket": ticket, "event": event, **facts}
