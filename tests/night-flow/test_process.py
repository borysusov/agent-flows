"""Running commands: their output, Ctrl+C, and a command that runs over its limit (#223)."""

import shutil
import sys
import tempfile
import time
import unittest

from fakes import nf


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


if __name__ == "__main__":
    unittest.main()
