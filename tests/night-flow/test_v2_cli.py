"""`night-flow start`, `report`, `review`, `config` and `setup` with `--v2` run the new code;
every other command line, each of those without `--v2` too, runs the old code unchanged.
`report` and `review` read only nights the new code made."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from fake_outside import night_v2
from fake_repo import cloned
from fakes import BIN, load  # it puts bin/ on the path
from nf import cli, lock, night, outside, screen
from nf.github import signed
from nightflow import cli as old_cli
from test_v2_config import run
from test_v2_end import FOUND, Team, fixes, night_pr

ENTRY = load("night_flow_entry", BIN / "night-flow")


class EntryPicksTheCode(unittest.TestCase):
    def test_start_v2_runs_the_new_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "start", "--v2"]), cli.main)

    def test_start_without_v2_runs_the_old_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "start"]), old_cli.main)
        self.assertIs(ENTRY.pick(["night-flow", "start", "--cap", "2"]), old_cli.main)

    def test_the_new_codes_commands_with_v2_run_the_new_code(self):
        for name in ("report", "review", "config", "setup"):
            self.assertIs(ENTRY.pick(["night-flow", name, "--v2"]), cli.main, name)
            self.assertIs(ENTRY.pick(["night-flow", name]), old_cli.main, name)

    def test_other_commands_run_the_old_code(self):
        self.assertIs(ENTRY.pick(["night-flow", "cost", "--v2"]), old_cli.main)
        self.assertIs(ENTRY.pick(["night-flow"]), old_cli.main)


def no_gh(test):
    """The command line without gh for `test`: the repo is o/app, its nights in a temp folder."""
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    found = types.SimpleNamespace(repo="o/app"), folder
    patch = mock.patch.object(cli, "github_of", return_value=found)
    patch.start()
    test.addCleanup(patch.stop)


class NewCli(unittest.TestCase):
    def setUp(self):  # the plain lines, also when the tests run in a terminal
        patch = mock.patch.object(screen, "wanted", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)
        no_gh(self)

    def test_start_v2_starts_a_night_in_the_checkout(self):
        _, _, top = cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start", "--v2"]), 0)
        gate, at, (date, _home), *_ = start.call_args.args
        self.assertIsInstance(gate, outside.Outside)
        self.assertEqual(at.resolve(), top.resolve())
        self.assertRegex(date, r"^\d{4}-\d\d-\d\d$")

    def test_start_v2_resume_resumes_the_latest_night(self):
        cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start", "--v2", "--resume"]), 0)
        self.assertTrue(start.call_args.args[4])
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


def cut_off(night):
    """`night` as a night cut off before it ended: no `ended` event, no report.md."""
    events = night.folder / "events.jsonl"
    kept = [x for x in events.read_text().splitlines() if '"event": "ended"' not in x]
    events.write_text("\n".join(kept) + "\n")
    (night.folder / "report.md").unlink()


class Report(unittest.TestCase):
    def test_it_prints_the_latest_nights_report(self):
        night = night_v2(self)
        code, out, _ = run(night.gate, night.home, "report", "--v2")
        self.assertEqual(code, 0)
        self.assertEqual(out, night.report + "\n")

    def test_it_prints_the_night_it_names_and_refuses_one_there_isnt(self):
        night = night_v2(self)
        code, out, _ = run(night.gate, night.home, "report", "--v2", "2026-12-21")
        self.assertEqual((code, out), (0, night.report + "\n"))
        code, _, err = run(night.gate, night.home, "report", "--v2", "2026-12-31")
        self.assertEqual(code, 1)
        self.assertIn("no night 2026-12-31 of the new code", err)

    def test_an_old_codes_night_is_not_read(self):
        night = night_v2(self)
        old = night.folder.parent / "2026-12-22"
        old.mkdir()
        (old / "report.md").write_text("an old night's report\n")
        _, out, _ = run(night.gate, night.home, "report", "--v2")
        self.assertEqual(out, night.report + "\n")
        self.assertEqual(run(night.gate, night.home, "report", "--v2", "2026-12-22")[0], 1)

    def test_a_cut_off_night_says_so_and_its_report_comes_from_its_events(self):
        night = night_v2(self)
        cut_off(night)
        code, out, _ = run(night.gate, night.home, "report", "--v2")
        self.assertEqual(code, 0)
        said = "The night 2026-12-21 was cut off: `night-flow start --v2 --resume` continues it."
        self.assertEqual(out.splitlines()[0], said)
        self.assertIn("- #1 Ticket 1: merged", out)

    def test_a_cut_off_night_that_isnt_the_latest_offers_no_resume(self):
        night = night_v2(self)
        cut_off(night)
        shutil.copytree(night.folder, night.folder.parent / "v2-2026-12-22")
        _, out, _ = run(night.gate, night.home, "report", "--v2", "2026-12-21")
        self.assertTrue(out.startswith("The night 2026-12-21 was cut off, "), out)
        self.assertNotIn("--resume", out)

    def test_one_cut_off_while_a_later_night_runs_is_not_said_to_run(self):
        night = night_v2(self)
        cut_off(night)
        with lock.held(night.folder.parent, "o/app"):
            lock.name(night.folder.parent, "2026-12-22")
            _, out, _ = run(night.gate, night.home, "report", "--v2", "2026-12-21")
        self.assertTrue(out.startswith("The night 2026-12-21 was cut off"), out)

    def test_no_night_yet_says_so(self):
        night = night_v2(self)
        shutil.rmtree(night.folder)
        code, _, err = run(night.gate, night.home, "report", "--v2")
        self.assertEqual(code, 1)
        self.assertIn("no night of the new code yet", err)


class Review(unittest.TestCase):
    def test_it_reviews_the_night_again_and_lands_a_fix_of_its_findings(self):
        night = night_v2(self)
        night.fake.team = Team([FOUND])
        code, out, _ = run(night.gate, night.home, "review", "--v2")
        self.assertEqual(code, 0, out)
        self.assertEqual(night.fake.team.kinds(), ["night-review", "night-fix", "ticket-review"])
        (fix,) = [p for p in fixes(night) if p["head"] == "review-fix/2026-12-21-again-1"]
        self.assertEqual(fix["base"], "night/2026-12-21")
        self.assertIsNotNone(fix["merged"])
        report = (night.folder / "report.md").read_text()
        self.assertIn(f"The night fix merged: {night.world.url(fix['number'])}", report)
        self.assertIn(f"1. {FOUND}", report)
        self.assertIn("Yes", report.split("## Can you merge?")[1].split("##")[0])
        self.assertEqual(night_pr(night)["body"], signed(report))

    def test_a_second_review_gets_a_branch_of_its_own(self):
        night = night_v2(self)
        for _ in range(2):
            night.fake.team = Team([FOUND])
            self.assertEqual(run(night.gate, night.home, "review", "--v2")[0], 0)
        heads = sorted(p["head"] for p in fixes(night))
        self.assertIn("review-fix/2026-12-21-again-2", heads)

    def test_a_night_that_merged_nothing_runs_no_agent(self):
        night = night_v2(self, tickets=())
        night.fake.asked.clear()
        code, out, _ = run(night.gate, night.home, "review", "--v2")
        self.assertEqual(code, 0)
        self.assertIn("nothing merged that night, nothing to review", out)
        self.assertEqual(night.fake.asked, [])

    def test_a_night_that_didnt_end_is_resumed_first(self):
        night = night_v2(self)
        cut_off(night)
        night.fake.asked.clear()
        code, _, err = run(night.gate, night.home, "review", "--v2")
        self.assertEqual(code, 1)
        self.assertIn("2026-12-21 hasn't ended: `night-flow start --v2 --resume`", err)
        self.assertEqual(night.fake.asked, [])


class Setup(unittest.TestCase):
    def home(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        return home

    def test_it_installs_a_launcher_that_runs_this_plugin(self):
        home = self.home()
        code, out, _ = run(None, home, "setup", "--v2")
        self.assertEqual(code, 0)
        launcher = home / ".local" / "bin" / "night-flow"
        self.assertIn(f"Installed {launcher}", out)
        self.assertTrue(os.access(launcher, os.X_OK))
        p = subprocess.run(
            [sys.executable, str(launcher), "start", "--v2", "--cap", "2"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(p.returncode, 2)
        self.assertIn("night-flow start --v2", p.stderr)

    def test_it_never_overwrites_a_file_that_isnt_its_launcher(self):
        home = self.home()
        mine = home / ".local" / "bin" / "night-flow"
        mine.parent.mkdir(parents=True)
        mine.write_text("#!/bin/sh\necho mine\n")
        code, _, err = run(None, home, "setup", "--v2")
        self.assertEqual(code, 1)
        self.assertIn("isn't night-flow's launcher", err)
        self.assertEqual(mine.read_text(), "#!/bin/sh\necho mine\n")

    def test_the_old_setups_launcher_is_replaced(self):
        home = self.home()
        with redirect_stdout(io.StringIO()):
            old_cli.setup(BIN.parent, home, "")
        self.assertEqual(run(None, home, "setup", "--v2")[0], 0)
        self.assertIn(str(BIN.parent), (home / ".local" / "bin" / "night-flow").read_text())


if __name__ == "__main__":
    unittest.main()
