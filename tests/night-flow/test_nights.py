"""A repo's nights: cleaning one's folder, and `start` deleting old ones."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub
from fakes import PLUGIN, nf, night_state


class CleanNight(unittest.TestCase):
    """#143: after the morning, a night's folder keeps only its report."""

    def test_only_the_report_remains(self):
        state = night_state(
            {"1": {"status": "merged"}}, log=lambda at: at("22:00:00").started(1, "a", "default")
        )
        (state / "wt" / "2" / "node_modules").mkdir(parents=True)
        (state / "fix.json").write_text("{}")
        (state / "report.md").write_text("# night-flow report")
        (state / "morning-risk.md").write_text("# risk")
        git = mock.Mock()
        with mock.patch.object(nf.process, "try_run", git):
            out = nf.clean_night(state)
        self.assertEqual(sorted(f.name for f in state.iterdir()), ["morning-risk.md", "report.md"])
        self.assertIn(
            mock.call("git", "worktree", "remove", "--force", str(state / "wt" / "2")),
            git.call_args_list,
        )
        self.assertIn("kept report.md", out)

    def test_a_night_without_a_report_is_left_alone(self):
        state = night_state({"1": {"status": "running"}})
        with self.assertRaises(SystemExit):
            nf.clean_night(state)
        self.assertTrue((state / "results.json").exists())

    def test_an_unreadable_results_file_runs_no_night(self):
        state = night_state({})
        (state / "report.md").write_text("# night-flow report")
        (state / "results.json").write_text("{cut off")
        self.assertIsNone(nf.kept_because(state))
        (state / "report.md").unlink()
        self.assertIn("was cut off before its end", nf.unfinished_line(state))


class StartCleansOldNights(unittest.TestCase):
    """#207: `night-flow start` deletes finished, reviewed nights beyond the 5 most recent, by
    `night-flow clean`'s rules; the morning no longer runs `clean`."""

    def nights(self, *kinds):
        """A home whose repo folder holds one night per kind, oldest first: `done` (report and
        morning), `unreviewed` (report, no morning), `running` (reviewed, but a night-flow runs
        it again now: a live pid) or `cut` (no report: resumable, or still running)."""
        home = Path(tempfile.mkdtemp())
        root = nf.repo_dir(home, "o/app")
        for i, kind in enumerate(kinds, 1):
            state = root / f"2026-11-{i:02d}"
            (state / "runs").mkdir(parents=True)
            (state / "snapshot.json").write_text('{"tickets": []}')
            pid = os.getpid() + 1 if kind == "running" else None
            (state / "results.json").write_text(json.dumps({nf.NIGHT: {"pid": pid}}))
            if kind != "cut":
                (state / "report.md").write_text("# night-flow report")
            if kind in ("done", "running"):
                (state / "morning.md").write_text("decisions")
        return home, root

    def start(self, home, running=()):
        github = FakeGitHub(
            {"repo view": {"nameWithOwner": "o/app", "defaultBranchRef": {"name": "main"}}}
        )
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.cli, "keep_awake"),
            mock.patch.object(nf.worktrees, "repo_top", lambda: home),
            mock.patch.object(
                nf.process,
                "try_run",
                lambda *c, **k: subprocess.CompletedProcess(c, 0, "night-flow", ""),
            ),
            mock.patch.object(nf.agent_processes, "alive", lambda pid: pid in running),
            mock.patch.object(nf.cli, "Night") as night,
            mock.patch.object(nf.Path, "home", lambda: home),
            contextlib.redirect_stdout(out),
        ):
            night.open.return_value.run.return_value = 0
            self.assertEqual(nf.command(["night-flow", "start"], github), 0)
        return out.getvalue()

    def test_seven_reviewed_nights_leave_the_five_most_recent(self):
        home, root = self.nights(*["done"] * 7)
        out = self.start(home)
        self.assertEqual(nf.night_names(root), [f"2026-11-{i:02d}" for i in range(3, 8)])
        self.assertIn("deleted 2 old nights: 2026-11-01, 2026-11-02", out)

    def test_a_running_resumable_or_unreviewed_night_stays(self):
        home, root = self.nights("running", "cut", "unreviewed", "done", *["done"] * 5)
        out = self.start(home, running=(os.getpid() + 1,))
        self.assertEqual(
            nf.night_names(root),
            ["2026-11-01", "2026-11-02", "2026-11-03"] + [f"2026-11-{i:02d}" for i in range(5, 10)],
        )
        self.assertIn("deleted 1 old night: 2026-11-04", out)

    def test_nothing_to_delete_says_nothing(self):
        home, root = self.nights(*["done"] * 5)
        out = self.start(home)
        self.assertEqual(len(nf.night_names(root)), 5)
        self.assertNotIn("deleted", out)

    def test_clean_by_hand_still_works(self):
        _, root = self.nights("unreviewed")
        state = root / "2026-11-01"
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.nights, "nights_folder", lambda github: root),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.main(["night-flow", "clean", "2026-11-01"]), 0)
        self.assertEqual(sorted(f.name for f in state.iterdir()), ["report.md"])
        self.assertIn("kept report.md", out.getvalue())


class ReviewCommand(unittest.TestCase):
    """#292: `night-flow review` on a night with nothing merged reviews nothing."""

    def review(self, results):
        root = Path(tempfile.mkdtemp()) / "o-app"
        (root / "2026-12-01").mkdir(parents=True)
        if results is not None:  # None: a cleaned night, whose results.json is gone
            (root / "2026-12-01" / "results.json").write_text(json.dumps(results))
        night = mock.Mock()
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.nights, "nights_folder", lambda github: root),
            mock.patch.object(nf.cli, "start_night", mock.Mock(return_value=night)) as start,
            mock.patch.object(nf.cli, "render_report", lambda path: "# report"),
            mock.patch.object(nf.cli, "write_html", lambda path: None),
            contextlib.redirect_stdout(out),
        ):
            code = nf.main(["night-flow", "review", "2026-12-01"])
        return code, out.getvalue(), start, night

    def test_nothing_merged_says_so_and_starts_no_agent(self):
        code, out, start, _ = self.review({"1": {"status": "stopped"}, "_night": {}})
        self.assertEqual(code, 0)
        self.assertEqual(out, "night-flow: nothing merged that night, nothing to review\n")
        start.assert_not_called()

    def test_a_merged_ticket_runs_the_review_as_before(self):
        code, out, start, night = self.review({"1": {"status": "merged"}, "_night": {}})
        self.assertEqual(code, 0)
        start.assert_called_once()
        night.parts.flow.night_review.assert_called_once_with()
        self.assertIn("# report", out)

    def test_a_cleaned_night_with_no_record_is_reviewed_as_before(self):
        # `clean` keeps only the report: no results.json says nothing about what merged
        code, out, _, night = self.review(None)
        self.assertEqual(code, 0)
        self.assertNotIn("nothing merged", out)
        night.parts.flow.night_review.assert_called_once_with()

    def test_the_morning_runs_it_only_when_something_merged(self):
        skill = (PLUGIN / "skills" / "morning" / "SKILL.md").read_text()
        step = next(line for line in skill.splitlines() if line.startswith("2. "))
        self.assertIn("nothing merged has no `## Review`", step)
        self.assertIn("If something merged and it is missing, run `night-flow review", step)


if __name__ == "__main__":
    unittest.main()
