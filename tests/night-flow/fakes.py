"""What every night-flow test starts from: the plugin's paths, its bin/ importable, and guards so
no test reaches a real remote, the real gh or the real claude. The fakes of a night's outside
world live beside it: fake_outside.py (the gateway's adapter and a whole night), fake_world.py
(GitHub), fake_team.py (the agents) and fake_repo.py (a real git repo)."""

import atexit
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
