"""What an agent leaves running is stopped when its run ends, also one that hit its time limit or
met Ctrl+C, and never a process of anything else. Real processes: a stand-in `claude` on the PATH
of its run alone starts a server in a session of its own, as Claude Code starts each command."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import fakes
from nf import leftovers, outside

SLEEP = "import time; time.sleep(60)"
STUBBORN = f"import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); {SLEEP}"
# the stand-in: starts SERVER's words in a new session, writes its pid, then does THEN
CLAUDE = f"""#!{sys.executable}
import json, os, signal, subprocess, sys, time
p = subprocess.Popen(json.loads(os.environ["SERVER"]), start_new_session=True)
with open("pid.new", "w") as f:
    f.write(str(p.pid))
time.sleep(0.5)
os.rename("pid.new", "pid")
exec(os.environ["THEN"])
"""
OWN_CLEANUP = """
def tidy(*_):
    open("tidied", "w").close()
    sys.exit(143)
signal.signal(signal.SIGTERM, tidy)
time.sleep(60)
"""
# another process that runs the stand-in, for a Ctrl+C of its own
RUNNER = "import sys; sys.path.insert(0, sys.argv[1]); from nf import outside; "
RUNNER += "outside.run_process(['claude'])"


def runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def kill(pid):
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGKILL)


class Leftovers(unittest.TestCase):
    def setUp(self):
        self.wt = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)
        (self.wt / "claude").write_text(CLAUDE)
        (self.wt / "claude").chmod(0o755)

    def env(self, then="print('done')", server=(sys.executable, "-c", SLEEP)):
        path = f"{self.wt}{os.pathsep}{os.environ['PATH']}"
        return {**os.environ, "PATH": path, "SERVER": json.dumps(server), "THEN": then}

    def claude(self, limit=30, **how):
        return outside.run_process(["claude"], cwd=self.wt, env=self.env(**how), limit=limit)

    def server(self):
        """The pid of the server the stand-in started, stopped at the latest as the test ends."""
        pid = int((self.wt / "pid").read_text())
        self.addCleanup(kill, pid)
        return pid

    def assertStops(self, pid):
        until = time.monotonic() + 5
        while runs(pid) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertFalse(runs(pid), "it still runs")

    def test_a_server_in_a_session_of_its_own_stops_as_the_run_ends(self):
        self.assertEqual(self.claude(), (0, "done\n", ""))
        self.assertStops(self.server())

    def test_a_server_that_ignores_the_first_signal_is_killed(self):
        with mock.patch.object(leftovers, "GRACE", 0.5):
            self.claude(server=(sys.executable, "-c", STUBBORN))
        self.assertStops(self.server())

    def test_a_shell_whose_environment_cant_be_read_stops_with_the_server_it_runs(self):
        """macOS shows no environment of its own programs, such as /bin/sh."""
        script = f"'{sys.executable}' -c '{SLEEP}'; sleep 60"
        self.claude(server=("/bin/sh", "-c", script))
        self.assertStops(self.server())

    def test_a_server_stops_as_its_run_hits_its_time_limit(self):
        code, _, _ = self.claude(then=SLEEP, limit=2)
        self.assertEqual(code, outside.HUNG)
        self.assertStops(self.server())

    def test_at_its_time_limit_claude_can_stop_its_own_commands(self):
        code, _, _ = self.claude(then=OWN_CLEANUP, limit=2)
        self.assertEqual(code, outside.HUNG)
        self.assertTrue((self.wt / "tidied").exists())
        self.server()

    def test_a_server_stops_on_ctrl_c(self):
        runner = subprocess.Popen(
            [sys.executable, "-c", RUNNER, str(fakes.BIN)],
            cwd=self.wt,
            env=self.env(then=SLEEP),
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.addCleanup(runner.wait)
        self.addCleanup(kill, runner.pid)
        until = time.monotonic() + 20
        while not (self.wt / "pid").exists() and time.monotonic() < until:
            time.sleep(0.05)
        server = self.server()
        os.kill(runner.pid, signal.SIGINT)
        runner.wait(20)
        self.assertStops(server)

    def test_a_process_of_another_run_or_of_none_goes_on(self):
        others = []
        for mark in ({}, {leftovers.MARK: "another-run"}):
            p = subprocess.Popen(
                [sys.executable, "-c", SLEEP], env={**os.environ, **mark}, start_new_session=True
            )
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            others.append(p)
        self.claude()
        self.assertStops(self.server())
        self.assertEqual([p.poll() for p in others], [None, None])

    def test_a_run_inside_another_agents_run_leaves_that_ones_processes_alone(self):
        outer = {leftovers.MARK: "the-outer-run"}
        p = subprocess.Popen([sys.executable, "-c", SLEEP], env={**os.environ, **outer})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with mock.patch.dict(os.environ, outer):
            self.claude()
            outside.run_process([sys.executable, "-c", ""])  # nor does a call that is no agent's
        self.assertStops(self.server())
        self.assertIsNone(p.poll())

    def test_a_failure_to_look_leaves_the_runs_answer_as_it_is(self):
        with mock.patch.object(leftovers, "environments", side_effect=OSError("no ps")):
            self.assertEqual(self.claude(), (0, "done\n", ""))
        self.server()


if __name__ == "__main__":
    unittest.main()
