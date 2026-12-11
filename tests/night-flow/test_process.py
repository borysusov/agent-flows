"""Running commands: their output, Ctrl+C, and a command that runs over its limit (#223)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_repo import commit, git, identity, owner_diff_tools
from fakes import nf

# a stand-in for gh or git: prints what it was run with, or does what FAKE_DO says
FAKE_TOOL = f"""#!{sys.executable}
import json, os, sys, time
do = os.environ.get("FAKE_DO", "")
if do == "hang":
    time.sleep(30)
if do == "hook":  # a hook it started, which outlives it unless its group goes too
    import subprocess
    hook = subprocess.Popen(["sleep", "30"])
    open(os.environ["FAKE_PID"], "w").write(str(hook.pid))
    time.sleep(30)
if do == "latin-1":
    sys.stdout.buffer.write("caf\\u00e9".encode("latin-1"))
    sys.exit(0)
keys = ("CI", "GIT_TERMINAL_PROMPT", "GIT_SSH_COMMAND")
print(json.dumps({{"env": {{k: os.environ.get(k) for k in keys}}, "stdin": sys.stdin.read()}}))
"""


def alive(pid):
    """Whether process `pid` still runs (a zombie, ended but not reaped, doesn't)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, check=False)
    return not state.stdout.strip().startswith(b"Z")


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
        self.assertEqual(type(local), nf.CommandFailed)  # a RuntimeError, as every other
        self.assertEqual(str(local), "git failed: boom")
        self.assertEqual(nf.failed(("git", "push"), "x" * 900).output, "x" * 900)  # all of it
        signed_out = nf.failed(("gh", "issue", "view", "1"), "HTTP 401: Bad credentials")
        self.assertIsInstance(signed_out, nf.NightStop)


class NetworkWords(unittest.TestCase):
    def test_gh_s_own_network_errors_are_network_errors(self):
        for err in (
            'Post "https://api.github.com/graphql": EOF',
            "dial tcp: lookup api.github.com on 127.0.0.53:53: server misbehaving",
            "fatal: unable to access: Temporary failure in name resolution",
        ):
            self.assertIsInstance(nf.failed(("gh", "pr", "view"), err), nf.NetworkError, err)
        # an EOF inside GitHub's answer, not at its end, is no network error
        self.assertNotIsInstance(nf.failed(("gh", "pr", "view"), "EOF in body: x"), nf.NetworkError)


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

    def test_an_ssh_that_isn_t_openssh_gets_no_openssh_option(self):
        # plink would fail on `-o`; it has its own -batch the owner may give
        for owner, kept in (
            ({"GIT_SSH_COMMAND": "plink -batch"}, "plink -batch"),
            ({"GIT_SSH_COMMAND": "", "GIT_SSH": "/p/TortoisePlink.exe"}, "/p/TortoisePlink.exe"),
            ({"GIT_SSH_COMMAND": "/opt/wrap", "GIT_SSH_VARIANT": "putty"}, "/opt/wrap"),
        ):
            with mock.patch.dict(os.environ, owner):
                seen = json.loads(nf.run("git", "status"))
            self.assertEqual(seen["env"]["GIT_SSH_COMMAND"], kept)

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

    def test_a_call_that_hangs_is_stopped_with_what_it_started(self):
        patch = mock.patch.object(nf.process, "CALL_LIMIT", 1)
        patch.start()
        self.addCleanup(patch.stop)
        pid = Path(tempfile.mkdtemp()) / "pid"
        with mock.patch.dict(os.environ, {"FAKE_DO": "hook", "FAKE_PID": str(pid)}):
            nf.try_run("git", "rebase", "main")
        hook = int(pid.read_text())
        deadline = time.monotonic() + 5
        while alive(hook) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(hook))

    def test_ctrl_c_stops_a_running_call(self):
        # a call runs in a group of its own, which the terminal's Ctrl+C doesn't reach
        stopped = []

        def call():
            try:
                nf.try_run("gh", "pr", "view")
            except nf.Stopped:
                stopped.append(True)

        with mock.patch.dict(os.environ, {"FAKE_DO": "hang"}):
            t = threading.Thread(target=call)
            t.start()
            time.sleep(0.5)
            nf.process.stop_calls()
            t.join(10)
        self.assertEqual(stopped, [True])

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


class PinnedGit(unittest.TestCase):
    """#474: git's output reads the same whatever color and prefix config the owner has."""

    def test_diff_and_grep_output_has_no_color_and_the_usual_prefixes(self):
        identity(self)
        wt = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, wt, ignore_errors=True)
        git("init", "-q", cwd=wt)
        for key in ("color.diff", "color.grep", "color.ui"):
            git("config", key, "always", cwd=wt)
        git("config", "diff.mnemonicPrefix", "true", cwd=wt)
        commit(wt, {"a.py": "x = 1\n"}, "base")
        (wt / "a.py").write_text("x = 2\n")
        diff = nf.run("git", "diff", cwd=wt)
        self.assertNotIn("\x1b", diff)
        self.assertIn("diff --git a/a.py b/a.py", diff)
        self.assertEqual(nf.run("git", "grep", "-n", "x", cwd=wt), "a.py:1:x = 2")

    def test_a_parsed_diff_skips_the_owners_external_diff_and_textconv(self):
        identity(self)
        wt = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, wt, ignore_errors=True)
        git("init", "-q", cwd=wt)
        owner_diff_tools(wt)
        commit(wt, {"a.py": "x = 1\n"}, "base")
        commit(wt, {"a.py": "x = 2\n"}, "change")
        diff = nf.git_diff(wt, "HEAD~1..HEAD")
        self.assertIn("-x = 1\n+x = 2\n", diff)
        self.assertNotIn("OWNER", diff)


if __name__ == "__main__":
    unittest.main()
