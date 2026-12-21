"""`night-flow start --v2` runs the new code; every other command line, `start` without
`--v2` too, runs the old code unchanged."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from fake_repo import cloned
from fakes import BIN, load  # it puts bin/ on the path
from nf import cli, night, outside
from nightflow import cli as old_cli

ENTRY = load("night_flow_entry", BIN / "night-flow")


class EntryPicksTheCode(unittest.TestCase):
    def test_start_v2_runs_the_new_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "start", "--v2"]), cli.main)

    def test_start_without_v2_runs_the_old_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "start"]), old_cli.main)
        self.assertIs(ENTRY.pick(["night-flow", "start", "--cap", "2"]), old_cli.main)

    def test_other_commands_run_the_old_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "report", "--v2"]), old_cli.main)
        self.assertIs(ENTRY.pick(["night-flow"]), old_cli.main)


class NewCli(unittest.TestCase):
    def test_start_v2_starts_a_night_in_the_checkout(self):
        _, _, top = cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start", "--v2"]), 0)
        gate, at, _home, date = start.call_args.args
        self.assertIsInstance(gate, outside.Outside)
        self.assertEqual(at.resolve(), top.resolve())
        self.assertRegex(date, r"^\d{4}-\d\d-\d\d$")

    def test_start_v2_resume_resumes_the_latest_night(self):
        cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start", "--v2", "--resume"]), 0)
        self.assertEqual(start.call_args.kwargs, {"resume": True})
        self.assertIs(ENTRY.pick(["night-flow", "start", "--v2", "--resume"]), cli.main)

    def test_outside_a_checkout_it_says_so(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tempfile.mkdtemp())
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(night, "start") as start:
            self.assertEqual(cli.main(["night-flow", "start", "--v2"]), 1)
        start.assert_not_called()
        self.assertIn("not a git repository", err.getvalue())

    def test_an_unknown_flag_says_what_v2_takes(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli.main(["night-flow", "start", "--v2", "--cap", "2"]), 2)
        self.assertIn("start --v2", err.getvalue())


if __name__ == "__main__":
    unittest.main()
