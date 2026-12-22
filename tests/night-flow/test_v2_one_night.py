"""One night-flow `--v2` command that changes things runs per repo at a time: while one does,
`start`, `start --resume` and `review` refuse, name its night and change nothing. The operating
system holds the lock, so a killed night leaves nothing to clean up."""

import contextlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import fakes
from fake_night import world_of
from fake_outside import FakeOutside
from fake_team import FakeTeam
from nf import cli, screen
from nf.outside import Outside
from test_v2_config import run

# a second process: a night's start checks, whose second gh call leaves a server behind in a
# session of its own, prints its pid and hangs. Its arguments: bin/, the home, the checkout
HOLDER = """
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from nf import cli
from nf.outside import Outside, run_process
SERVER = '''
import subprocess, sys
p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"],
                     start_new_session=True, close_fds=False)
print(p.pid)
'''
def run(cmd, **how):
    if cmd[0] == "git":
        return 0, sys.argv[3], ""
    if cmd[1:3] == ["repo", "view"]:
        return 0, json.dumps({"nameWithOwner": "o/app"}), ""
    print(run_process([sys.executable, "-c", SERVER])[1], flush=True)
    time.sleep(300)
cli.command(["night-flow", "start", "--v2"], Outside(run), Path(sys.argv[2]))
"""


def everything(folder):
    """Each file and folder under `folder`, with a file's bytes."""
    return {p: p.is_file() and p.read_bytes() for p in folder.rglob("*")}


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Meanwhile(FakeTeam):
    """The FakeTeam; `meanwhile()` runs once, during the first agent run of `kind`."""

    def __init__(self, kind, meanwhile):
        super().__init__()
        self.kind, self.meanwhile = kind, meanwhile

    def job(self, asked):
        if asked.kind == self.kind and self.meanwhile:
            meanwhile, self.meanwhile = self.meanwhile, None
            meanwhile()
        return super().job(asked)


class OneNight(unittest.TestCase):
    def setUp(self):
        for name in ("keep_awake", "hang_up_as_ctrl_c"):
            patch = mock.patch.object(cli, name)
            patch.start()
            self.addCleanup(patch.stop)
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.id = date.today().isoformat()
        self.running = f"night {self.id} is running on o/app"

    def fake(self, tickets=(1,)):
        _, self.top, world = world_of(self, tickets)
        return FakeOutside(world)

    def command(self, fake, *words):
        gate = Outside(fake, now=fake.clock.now, sleep=fake.clock.sleep)
        return run(gate, self.home, *words, "--v2")

    def refused(self, fake, *words, names=None):
        """`words` while another runs: refused with `names`, and nothing written or sent."""
        repo, origin = self.home / ".night-flow" / "o-app", fake.world.origin
        before, sent = (everything(repo), origin.git("show-ref").stdout), []

        def seen(cmd, **how):
            sent.append(cmd[:3])
            return fake(cmd, **how)

        gate = Outside(seen, now=fake.clock.now, sleep=fake.clock.sleep)
        code, out, err = run(gate, self.home, *words, "--v2")
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn(names or self.running, err)
        self.assertEqual((everything(repo), origin.git("show-ref").stdout), before)
        reads = [["git", "rev-parse", "--show-toplevel"], ["gh", "repo", "view"]]
        self.assertEqual(sent, reads)

    def during(self, kind, meanwhile, *words, fake=None):
        """Run `words` with `meanwhile(fake)` during its first agent run of `kind`: it goes on
        and ends well. Return the fake."""
        fake = fake or self.fake()
        fake.team = Meanwhile(kind, lambda: meanwhile(fake))
        code, out, err = self.command(fake, *words)
        self.assertIsNone(fake.team.meanwhile, "the agent never ran")
        self.assertEqual(code, 0, out + err)
        return fake


class WhileANightRuns(OneNight):
    def test_a_second_start_is_refused(self):
        self.during("build", lambda fake: self.refused(fake, "start"), "start")

    def test_a_resume_is_refused(self):
        self.during("build", lambda fake: self.refused(fake, "start", "--resume"), "start")

    def test_a_review_is_refused(self):
        self.during("build", lambda fake: self.refused(fake, "review"), "start")

    def test_a_start_during_a_review_is_refused(self):
        fake = self.fake()
        self.assertEqual(self.command(fake, "start")[0], 0)
        self.during("night-review", lambda f: self.refused(f, "start"), "review", fake=fake)

    def test_on_the_live_screen_the_refusal_is_all_that_stays(self):
        def on_a_terminal(fake):
            both = Terminal()  # stdout and stderr, as on a real terminal
            gate = Outside(fake, now=fake.clock.now, sleep=fake.clock.sleep)
            shown = mock.patch.object(screen, "wanted", return_value=True)
            with shown, contextlib.redirect_stdout(both), contextlib.redirect_stderr(both):
                self.assertEqual(cli.command(["night-flow", "start", "--v2"], gate, self.home), 1)
            self.assertTrue(both.getvalue().startswith(screen.OWN))
            left = both.getvalue().split(screen.BACK)[1]
            self.assertEqual(left.count("\n"), 1, left)
            self.assertIn(self.running, left)

        self.during("build", on_a_terminal, "start")

    def test_report_and_config_still_work(self):
        def both(fake):
            code, out, _ = self.command(fake, "report")
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith(f"The night {self.id} is still running"), out)
            self.assertEqual(self.command(fake, "config")[0], 0)
            self.assertEqual(self.command(fake, "config", "set", "model", "m")[0], 0)

        self.during("build", both, "start")

    def test_another_repo_has_its_own(self):
        other, there = self.fake((7,)), self.top
        other.world.repo = other.world.origin_name = "o/other"

        def start_there(_):
            here = Path.cwd()
            os.chdir(there)
            code, out, err = self.command(other, "start")
            os.chdir(here)
            self.assertEqual(code, 0, out + err)

        self.during("build", start_there, "start")
        self.assertEqual(len(list((self.home / ".night-flow" / "o-other").glob("v2-*"))), 1)


class TheLock(OneNight):
    def test_a_kill_leaves_nothing_to_clean_up_even_with_a_server_still_running(self):
        fake = self.fake()
        holder = subprocess.Popen(
            [sys.executable, "-c", HOLDER, str(fakes.BIN), str(self.home), str(self.top)],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        server = int(holder.stdout.readline())
        self.addCleanup(os.kill, server, signal.SIGKILL)
        self.refused(fake, "start", names="a night still in its start checks is running on o/app")
        holder.kill()
        holder.wait()
        code, out, err = self.command(fake, "start")
        self.assertEqual(code, 0, out + err)
        os.kill(server, 0)  # it outlived the night that started it

    def test_a_folder_that_cant_be_locked_says_so(self):
        fake = self.fake()
        (self.home / ".night-flow").write_text("a file, not a folder")
        code, _, err = self.command(fake, "start")
        self.assertEqual(code, 1)
        self.assertIn("can't lock", err)


if __name__ == "__main__":
    unittest.main()
