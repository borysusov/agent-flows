"""Running commands: their output, Ctrl+C, and a command that runs over its limit (#223)."""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fakes import nf

# a stand-in for gh or git: prints what it was run with, or does what FAKE_DO says
FAKE_TOOL = f"""#!{sys.executable}
import json, os, sys, time
do = os.environ.get("FAKE_DO", "")
if do == "hang":
    time.sleep(30)
if do == "latin-1":
    sys.stdout.buffer.write("caf\\u00e9".encode("latin-1"))
    sys.exit(0)
keys = ("CI", "GIT_TERMINAL_PROMPT", "GIT_SSH_COMMAND")
print(json.dumps({{"env": {{k: os.environ.get(k) for k in keys}}, "stdin": sys.stdin.read()}}))
"""


class Commands(unittest.TestCase):
    def setUp(self):
        self.wt = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)

    def test_a_command_cut_by_ctrl_c_is_not_a_ticket_error(self):
        # git or gh in a ticket's thread gets the terminal's Ctrl+C too: the ticket must not
        # be stopped with a comment on the issue
        kill = "import os, signal; os.kill(os.getpid(), signal.SIGINT)"
        with self.assertRaises(nf.Stopped):
            nf.try_run(sys.executable, "-c", kill)
        with self.assertRaises(nf.Stopped):
            nf.try_run("exit 130")
        self.assertEqual(nf.try_run("exit 3").returncode, 3)

    def test_run_strips_its_output_unless_told_not_to(self):
        cmd = (sys.executable, "-c", "print('  a  ')")
        self.assertEqual(nf.run(*cmd), "a")
        self.assertEqual(nf.run(*cmd, strip=False), "  a  \n")

    def test_a_server_that_left_the_group_cant_hold_a_command_past_its_limit(self):
        # a daemonised server: its own session, our output pipe still open
        daemon = (
            f'{sys.executable} -c "import subprocess; '
            "subprocess.Popen(['sleep', '20'], start_new_session=True)\"; echo started; sleep 20"
        )
        start = time.monotonic()
        code, output = nf.run_command(daemon, self.wt, limit=1)
        self.assertLess(time.monotonic() - start, 10)
        self.assertIsNone(code)
        self.assertIn("started", output)


class FailedMessage(unittest.TestCase):
    """A failed command's message: its first words and its error, never its values (#449)."""

    BODY = "A long PR body. " * 256

    def test_it_names_the_command_and_its_error_and_never_a_value(self):
        cmd = ("gh", "pr", "create", "--title", "Fix the cart", "--body", self.BODY)
        err = nf.failed(cmd, "HTTP 422: Validation Failed")
        self.assertEqual(str(err), "gh pr create failed: HTTP 422: Validation Failed")
        self.assertIsInstance(err, nf.GitHubError)

    def test_it_holds_the_end_of_a_long_error_in_300_characters(self):
        err = str(nf.failed(("git", "push", "origin", "ticket/1"), "x" * 1000 + " rejected"))
        self.assertTrue(err.startswith("git push failed: "))
        self.assertTrue(err.endswith(" rejected"))
        self.assertLessEqual(len(err), 300)

    def test_its_kind_of_error_still_reads_the_whole_command(self):
        dns = "fatal: unable to access: Could not resolve host: github.com"
        self.assertIsInstance(nf.failed(("git", "push", "origin", "t"), dns), nf.NetworkError)
        self.assertIsInstance(nf.failed(("gh", "pr", "view", "1"), "HTTP 502"), nf.NetworkError)
        local = nf.failed(("git", "-c", "commit.gpgsign=false", "rebase", "main"), "boom")
        self.assertEqual(type(local), RuntimeError)
        self.assertEqual(str(local), "git failed: boom")
        signed_out = nf.failed(("gh", "issue", "view", "1"), "HTTP 401: Bad credentials")
        self.assertIsInstance(signed_out, nf.NightStop)


class GhAndGit(unittest.TestCase):
    """A gh or git call can't wait on a person: no stdin, no prompt, a time limit (#464)."""

    def setUp(self):
        tools = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tools, ignore_errors=True)
        for name in ("gh", "git"):
            (tools / name).write_text(FAKE_TOOL)
            (tools / name).chmod(0o755)
        path = f"{tools}{os.pathsep}{os.environ['PATH']}"
        env = mock.patch.dict(os.environ, {"PATH": path, "GIT_SSH_COMMAND": "ssh -i key"})
        env.start()
        self.addCleanup(env.stop)

    def test_a_call_reads_no_stdin_and_meets_no_prompt(self):
        for tool in ("gh", "git"):
            seen = json.loads(nf.run(tool, "status"))
            self.assertEqual(seen["stdin"], "")
            self.assertEqual(seen["env"]["CI"], "1")
            self.assertEqual(seen["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(seen["env"]["GIT_SSH_COMMAND"], "ssh -i key -o batchmode=yes")

    def test_a_call_that_hangs_is_stopped_at_its_limit(self):
        patch = mock.patch.object(nf.process, "CALL_LIMIT", 1)
        patch.start()
        self.addCleanup(patch.stop)
        start = time.monotonic()
        with mock.patch.dict(os.environ, {"FAKE_DO": "hang"}):
            r = nf.try_run("git", "rebase", "main")
        self.assertLess(time.monotonic() - start, 10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("timed out", r.stderr)

    def test_output_that_is_not_utf_8_reads_with_a_stand_in_for_each_odd_byte(self):
        # #466: a Latin-1 file in a diff
        with mock.patch.dict(os.environ, {"FAKE_DO": "latin-1"}):
            self.assertEqual(nf.run("git", "diff"), "caf�")

    def test_a_network_git_call_waits_on_github_not_on_the_git_lock(self):
        done = []
        with nf.process.GIT_LOCK:
            fetch = threading.Thread(target=lambda: done.append(nf.run("git", "fetch")))
            fetch.start()
            fetch.join(5)
        self.assertTrue(done)


if __name__ == "__main__":
    unittest.main()
