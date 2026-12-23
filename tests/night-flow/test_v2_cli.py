"""night-flow's commands: `start`, `report`, `review`, `config` and `setup`, the launcher that
runs them, and the usage for anything else. `report` and `review` can't read a night from before
0.13.0, and say so."""

import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from fake_outside import night_v2
from fake_repo import cloned
from fakes import BIN  # it puts bin/ on the path
from nf import cli, events, lock, night, outside, screen
from nf.github import signed
from test_v2_config import run
from test_v2_end import FOUND, NIGHT, Team, fixes, night_pr
from test_v2_queue import Blocks
from test_v2_resume import agent, before_ticket, cut_and_resume, cut_when


def entry(home, *words):
    """The real bin/night-flow with `words`, in the folder `home`, which is no checkout: no
    night can start there."""
    exe = [sys.executable, str(BIN / "night-flow")]
    return subprocess.run([*exe, *words], cwd=home, capture_output=True, text=True, check=False)


class TheEntry(unittest.TestCase):
    def test_no_command_or_one_there_isnt_gets_the_usage(self):
        gone = (["check"], ["clean"], ["cost"], ["--v1"], ["start", "--v1"], ["report", "--v1"])
        for words in ([], ["strat"], *gone, ["review", "--v1"]):
            p = entry(tempfile.mkdtemp(), *words)
            self.assertEqual((p.returncode, p.stdout), (2, ""), words)
            self.assertEqual(p.stderr, cli.USAGE + "\n", words)

    def test_the_usage_names_each_command(self):
        for name in cli.COMMANDS:
            self.assertIn(f"  night-flow {name} ", cli.USAGE)

    def test_a_command_runs_and_exits_with_its_code(self):
        p = entry(tempfile.mkdtemp(), "report")
        self.assertEqual(p.returncode, 1)
        self.assertIn("not a git repository", p.stderr)

    def test_a_leftover_v2_does_nothing(self):
        for words in (["start"], ["start", "--resume"], ["config", "set", "setup", "npm ci"]):
            ran = mock.Mock(return_value=0)
            with mock.patch.dict(cli.COMMANDS, {words[0]: ran}):
                self.assertEqual(cli.main(["night-flow", *words, "--v2"]), 0)
            self.assertEqual(ran.call_args.args[2], words[1:])


class KeepAwake(unittest.TestCase):
    def kept(self, platform, **popen):
        on = mock.patch.object(cli.sys, "platform", platform)
        with on, mock.patch.object(cli.subprocess, "Popen", **popen) as started:
            cli.keep_awake()
        return started

    def test_on_a_mac_caffeinate_lives_as_long_as_this_process(self):
        awake = ["caffeinate", "-i", "-w", str(os.getpid())]
        self.kept("darwin").assert_called_once_with(awake)

    def test_elsewhere_nothing_and_a_mac_without_it_goes_on(self):
        self.kept("linux").assert_not_called()
        self.kept("darwin", side_effect=FileNotFoundError("caffeinate"))


@unittest.skipUnless(hasattr(signal, "SIGHUP"), "no SIGHUP on Windows")
class HangUp(unittest.TestCase):
    """A closed terminal or a dropped SSH, in a process of its own: it closes its output."""

    CODE = (
        "import os, signal; from nf import cli\n"
        "cli.hang_up_as_ctrl_c()\n"
        "try:\n    os.kill(os.getpid(), signal.SIGHUP); code = 3\n"
        "except KeyboardInterrupt:\n"
        "    os.kill(os.getpid(), signal.SIGHUP); print('to nobody', flush=True); code = 4\n"
        "os._exit(code)"
    )

    def hung_up(self, before):
        cmd = [sys.executable, "-c", f"import signal; {before}\n{self.CODE}"]
        env = {**os.environ, "PYTHONPATH": str(BIN)}
        return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)

    def test_it_ends_as_ctrl_c_and_a_second_one_cant_cut_the_stop_short(self):
        p = self.hung_up("signal.signal(signal.SIGHUP, signal.SIG_DFL)")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (4, "", ""))

    def test_under_nohup_it_stays_ignored(self):
        p = self.hung_up("signal.signal(signal.SIGHUP, signal.SIG_IGN)")
        self.assertEqual((p.returncode, p.stderr), (3, ""))

    def test_start_and_review_hold_it(self):
        cloned(self, {"README.md": "# app\n"})
        no_gh(self)
        for command in ("start", "review"):
            with (
                mock.patch.object(screen, "wanted", return_value=False),
                mock.patch.object(cli, "keep_awake"),
                mock.patch.object(cli, "hang_up_as_ctrl_c") as held,
                mock.patch.object(night, command, return_value=0),
            ):
                self.assertEqual(cli.main(["night-flow", command]), 0)
            held.assert_called_once_with()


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

    def test_start_starts_a_night_in_the_checkout(self):
        _, _, top = cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start"]), 0)
        gate, at, (date, _home), *_ = start.call_args.args
        self.assertIsInstance(gate, outside.Outside)
        self.assertEqual(at.resolve(), top.resolve())
        self.assertRegex(date, r"^\d{4}-\d\d-\d\d$")

    def test_start_resume_resumes_the_latest_night(self):
        cloned(self, {"README.md": "# app\n"})
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start", "--resume"]), 0)
        self.assertTrue(start.call_args.args[4])

    def test_outside_a_checkout_it_says_so(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tempfile.mkdtemp())
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(night, "start") as start:
            self.assertEqual(cli.main(["night-flow", "start"]), 1)
        start.assert_not_called()
        self.assertIn("not a git repository", err.getvalue())

    def test_start_and_review_keep_the_mac_awake(self):
        cloned(self, {"README.md": "# app\n"})
        for command in ("start", "review"):
            awake = mock.Mock()
            kept = lambda *a, awake=awake: awake.assert_called_once_with() or 0  # noqa: E731
            patch = mock.patch.object(night, command, side_effect=kept)
            with mock.patch.object(cli, "keep_awake", awake), patch as ran:
                self.assertEqual(cli.main(["night-flow", command]), 0)
            ran.assert_called_once()

    def test_an_unknown_flag_says_what_start_takes(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli.main(["night-flow", "start", "--cap", "2"]), 2)
        self.assertIn("night-flow start [--resume]", err.getvalue())


def cut_off(night):
    """`night` as a night cut off before it ended: no `ended` event, no report.md."""
    events = night.folder / "events.jsonl"
    kept = [x for x in events.read_text().splitlines() if '"event": "ended"' not in x]
    events.write_text("\n".join(kept) + "\n")
    (night.folder / "report.md").unlink()


class Report(unittest.TestCase):
    def test_it_prints_the_latest_nights_report(self):
        night = night_v2(self)
        code, out, _ = run(night.gate, night.home, "report")
        self.assertEqual(code, 0)
        self.assertEqual(out, night.report + "\n")

    def test_it_prints_the_night_it_names_and_refuses_one_there_isnt(self):
        night = night_v2(self)
        code, out, _ = run(night.gate, night.home, "report", "2026-12-21")
        self.assertEqual((code, out), (0, night.report + "\n"))
        code, _, err = run(night.gate, night.home, "report", "2026-12-31")
        self.assertEqual(code, 1)
        self.assertIn("o/app has no night 2026-12-31\n", err)

    def test_a_night_from_before_0_13_0_is_not_read(self):
        night = night_v2(self)
        old = night.folder.parent / "2026-12-22"
        old.mkdir()
        (old / "report.md").write_text("an old night's report\n")
        _, out, _ = run(night.gate, night.home, "report")
        self.assertEqual(out, night.report + "\n")
        for command in ("report", "review"):
            code, _, err = run(night.gate, night.home, command, "2026-12-22")
            self.assertEqual(code, 1)
            self.assertIn("2026-12-22 is a night from before 0.13.0", err)
            self.assertIn(f"the files stay in {old.parent}\n", err)
        self.assertEqual((old / "report.md").read_text(), "an old night's report\n")

    def test_a_cut_off_night_says_so_and_its_report_comes_from_its_events(self):
        night = night_v2(self)
        cut_off(night)
        code, out, _ = run(night.gate, night.home, "report")
        self.assertEqual(code, 0)
        said = "The night 2026-12-21 was cut off: `night-flow start --resume` continues it."
        self.assertEqual(out.splitlines()[0], said)
        self.assertIn("- #1 Ticket 1: merged", out)

    def test_a_cut_off_night_that_isnt_the_latest_offers_no_resume(self):
        night = night_v2(self)
        cut_off(night)
        shutil.copytree(night.folder, night.folder.parent / "v2-2026-12-22")
        _, out, _ = run(night.gate, night.home, "report", "2026-12-21")
        self.assertTrue(out.startswith("The night 2026-12-21 was cut off, "), out)
        self.assertNotIn("--resume", out)

    def test_one_cut_off_while_a_later_night_runs_is_not_said_to_run(self):
        night = night_v2(self)
        cut_off(night)
        with lock.held(night.folder.parent, "o/app"):
            lock.name(night.folder.parent, "2026-12-22")
            _, out, _ = run(night.gate, night.home, "report", "2026-12-21")
        self.assertTrue(out.startswith("The night 2026-12-21 was cut off"), out)

    def test_no_night_yet_says_so(self):
        night = night_v2(self)
        shutil.rmtree(night.folder)
        code, _, err = run(night.gate, night.home, "report")
        said = "night-flow report: o/app has no night yet: `night-flow start` runs one\n"
        self.assertEqual((code, err), (1, said))

    def test_with_only_nights_from_before_0_13_0_each_command_says_so(self):
        night = night_v2(self)
        night.folder.rename(night.folder.parent / "2026-12-21")
        said = "o/app has only nights from before 0.13.0, which night-flow can't show or resume"
        for words in (["report"], ["review"], ["start", "--resume"]):
            code, out, err = run(night.gate, night.home, *words)
            self.assertEqual(code, 1, words)
            self.assertIn(said, out + err, words)


class Review(unittest.TestCase):
    def test_it_reviews_the_night_again_and_lands_a_fix_of_its_findings(self):
        night = night_v2(self)
        night.fake.team = Team([FOUND])
        code, out, _ = run(night.gate, night.home, "review")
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
            self.assertEqual(run(night.gate, night.home, "review")[0], 0)
        heads = sorted(p["head"] for p in fixes(night))
        self.assertIn("review-fix/2026-12-21-again-2", heads)

    def test_a_night_that_merged_nothing_runs_no_agent(self):
        night = night_v2(self, tickets=())
        night.fake.asked.clear()
        code, out, _ = run(night.gate, night.home, "review")
        self.assertEqual(code, 0)
        self.assertIn("nothing merged that night, nothing to review", out)
        self.assertEqual(night.fake.asked, [])

    def test_a_failed_git_call_as_it_starts_ends_in_gits_words_and_changes_no_report(self):
        night = night_v2(self)
        night.fake.asked.clear()
        words = "fatal: unable to access origin: Could not resolve host"
        fault = night.fake.fail(
            "git ls-remote --heads origin refs/heads/review-fix/", words, times=None
        )
        code, out, err = run(night.gate, night.home, "review")
        self.assertEqual((code, err), (1, f"night-flow review: {words}\n"))
        self.assertNotIn("traceback", out)
        self.assertFalse((night.folder / "traceback.txt").exists())
        self.assertEqual(night.fake.asked, [])
        _, report, _ = run(night.gate, night.home, "report")
        self.assertEqual(report, f"{night.report}\n")
        night.fake.faults.remove(fault)
        code, _, _ = run(night.gate, night.home, "review")
        self.assertEqual((code, [a.kind for a in night.fake.asked]), (0, ["night-review"]))

    def test_a_night_that_didnt_end_is_resumed_first(self):
        night = night_v2(self)
        cut_off(night)
        night.fake.asked.clear()
        code, _, err = run(night.gate, night.home, "review")
        self.assertEqual(code, 1)
        self.assertIn("2026-12-21 hasn't ended: `night-flow start --resume`", err)
        self.assertEqual(night.fake.asked, [])


class ReviewAfterAnEarlyStop(unittest.TestCase):
    """A night that merged ticket 1, then stopped as 2 and 3 stopped with the same words, so
    4 never started and the night's end never ran: `review` runs it."""

    STOP = "two tickets in a row stopped with: no spec"

    def night(self, blocked=(2, 3)):
        team = Blocks(dict.fromkeys(blocked, "no spec"))
        night = night_v2(self, tickets=(1, 2, 3, 4), team=team)
        self.assertEqual([p for p in night.world.prs.values() if p["head"] == NIGHT], [])
        night.fake.team = Team()
        return night

    def review(self, night):
        """Review `night`; return its exit code, its report and that report's answer to "Can
        you merge?"."""
        code, _, _ = run(night.gate, night.home, "review")
        report = (night.folder / "report.md").read_text()
        return code, report, self.answer(report)

    def answer(self, report):
        return report.split("## Can you merge?\n\n")[1].split("\n")[0]

    def test_before_the_review_the_stop_is_why_not(self):
        self.assertIn(f"No: the night stopped: {self.STOP}", self.answer(self.night().report))

    def test_a_clean_review_says_yes_and_still_tells_of_the_stop(self):
        night = self.night()
        code, report, answer = self.review(night)
        self.assertEqual(code, 0, report)
        self.assertEqual(
            answer, "Yes: CI is green on the night PR, and the night review left nothing to fix."
        )
        self.assertIn(f"\nThe night stopped: {self.STOP}\n", report)
        self.assertIn("- #3 Ticket 3: stopped: no spec\n", report)
        self.assertIn("- #4 Ticket 4: not started: the night stopped\n", report)
        self.assertEqual(night_pr(night)["body"], signed(report))

    def test_a_review_that_stops_asks_or_leaves_a_finding_says_no_with_that_alone(self):
        def leaves(asked):
            return {**fix(asked), "left": [{"finding": 1, "why": "yours to pick"}]}

        leaving = Team([FOUND])
        fix, leaving.fix = leaving.fix, leaves
        for team, why in (
            (Team({"status": "blocked", "message": "no diff"}), "the night review stopped: no"),
            (Team({"status": "question", "message": "ms or s?"}), "the night review asks you"),
            (leaving, f"a finding left unfixed needs your decision: {FOUND}"),
        ):
            with self.subTest(why):
                night = self.night()
                night.fake.team = team
                _, report, answer = self.review(night)
                self.assertTrue(answer.startswith(f"No: {why}"), answer)
                self.assertNotIn("the night stopped", answer)
                self.assertEqual(night_pr(night)["body"], signed(report))

    def test_a_night_pr_whose_ci_stays_red_says_no_with_that_alone(self):
        night = self.night()
        world = night.world
        world.when(f"pr create --head {NIGHT}", lambda: world.red.update(test=99))
        code, report, answer = self.review(night)
        self.assertEqual(code, 1)
        self.assertTrue(answer.startswith("No: CI on the night PR stopped: CI is still"), answer)
        self.assertEqual(night_pr(night)["body"], signed(report))

    def test_ctrl_c_in_the_review_says_no_and_a_later_review_can_say_yes(self):
        night = self.night()
        whole, night.gate.run = night.gate.run, cut_when(night.fake, agent("review", "2026-12-21"))
        code, _, answer = self.review(night)
        self.assertEqual((code, answer), (130, "No: CI on the night PR hasn't passed."))
        night.gate.run = whole
        self.assertTrue(self.review(night)[2].startswith("Yes: "))

    def test_a_resumed_night_that_stopped_early_says_yes_after_its_review(self):
        team = Blocks({2: "no spec", 3: "no spec"})
        night = cut_and_resume(self, before_ticket(3), team=team)
        self.assertIn(f"No: the night stopped: {self.STOP}", self.answer(night.report))
        night.fake.team = Team()
        _, report, answer = self.review(night)
        self.assertTrue(answer.startswith("Yes: "), answer)
        self.assertIn(f"\nThe night stopped: {self.STOP}\n", report)
        self.assertNotIn("Ctrl+C", report)

    def test_a_stop_after_the_review_began_is_a_reason_again(self):
        night = self.night()
        self.review(night)
        events.Events(night.folder, say=lambda line: None).log("night", "stopped", words="later")
        _, out, _ = run(night.gate, night.home, "report")
        self.assertEqual(self.answer(out), "No: the night stopped: later.")

    def test_a_night_that_merged_nothing_still_says_no(self):
        night = self.night(blocked=(1, 2))
        _, _, answer = self.review(night)
        self.assertIn(self.STOP, answer)
        self.assertIn("no ticket merged, so there is nothing to merge", answer)


class Setup(unittest.TestCase):
    def home(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        return home

    def test_it_installs_a_launcher_that_runs_this_plugin(self):
        home = self.home()
        code, out, _ = run(None, home, "setup")
        self.assertEqual(code, 0)
        launcher = home / ".local" / "bin" / "night-flow"
        self.assertIn(f"Installed {launcher}", out)
        self.assertTrue(os.access(launcher, os.X_OK))
        p = subprocess.run(
            [sys.executable, str(launcher), "start", "--cap", "2"],
            cwd=home,  # no checkout: whatever code it runs, no night can start here
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(p.returncode, 2)
        self.assertIn("night-flow start [--resume]", p.stderr)

    def test_it_never_overwrites_a_file_that_isnt_its_launcher(self):
        home = self.home()
        mine = home / ".local" / "bin" / "night-flow"
        mine.parent.mkdir(parents=True)
        mine.write_text("#!/bin/sh\necho mine\n")
        code, _, err = run(None, home, "setup")
        self.assertEqual(code, 1)
        self.assertIn("isn't night-flow's launcher", err)
        self.assertEqual(mine.read_text(), "#!/bin/sh\necho mine\n")

    def test_an_earlier_versions_launcher_is_replaced(self):
        home = self.home()
        launcher = home / ".local" / "bin" / "night-flow"
        launcher.parent.mkdir(parents=True)
        # the comment every version's setup has written, 0.12's too
        launcher.write_text("# written by `night-flow setup`: runs the newest night-flow\n")
        self.assertEqual(run(None, home, "setup")[0], 0)
        self.assertIn(str(BIN.parent), launcher.read_text())


class Launcher(unittest.TestCase):
    """The launcher setup writes, on a fake plugin cache and a fake home."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def plugin(self, *path):
        """A plugin at `path` whose command prints that folder's name and its words."""
        exe = self.root.joinpath(*path, "bin", "night-flow")
        exe.parent.mkdir(parents=True)
        exe.write_text(f"import sys\nprint({path[-1]!r}, *sys.argv[1:])\n")
        return exe.parents[1]

    def launch(self, *words):
        exe = str(self.root / ".local" / "bin" / "night-flow")
        return subprocess.run([exe, *words], check=True, capture_output=True, text=True).stdout

    def install(self, plugin):
        with mock.patch.object(cli, "PLUGIN", plugin):
            self.assertEqual(run(None, self.root, "setup")[0], 0)

    def test_it_runs_the_newest_version_also_after_an_update(self):
        first, *_ = [self.plugin("cache", v) for v in ("0.2.0", "0.10.0", "0.9.1")]
        self.install(first)
        self.assertEqual(self.launch("start"), "0.10.0 start\n")
        self.plugin("cache", "0.11.0")  # a plugin update; setup doesn't run again
        self.assertEqual(self.launch("start", "--resume"), "0.11.0 start --resume\n")

    def test_a_plugin_outside_the_cache_runs_itself(self):
        self.plugin("plugins", "9.9.9")
        self.install(self.plugin("plugins", "night-flow"))
        self.assertEqual(self.launch(), "night-flow\n")


if __name__ == "__main__":
    unittest.main()
