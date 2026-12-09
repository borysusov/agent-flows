"""A night's folder: its paths and its record files, read and written whole."""

import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import nf, night_state


@contextlib.contextmanager
def cut_off():
    """Every file write inside stops before it is on disk, as Ctrl+C or a crash in the middle
    of it would."""

    def stop(fd):
        raise KeyboardInterrupt

    with mock.patch.object(nf.night_folder.os, "fsync", stop):
        try:
            yield
        except KeyboardInterrupt:
            return
    raise AssertionError("no write was cut off")


class DropReport(unittest.TestCase):
    """An earlier start's report and page go when the night starts again: it is not done."""

    def test_the_report_and_its_page_go_and_nothing_else(self):
        folder = nf.NightFolder(Path(tempfile.mkdtemp()))
        for path in (folder.report, folder.page, folder.results):
            path.write_text("x")
        folder.drop_report()
        folder.drop_report()  # with none left, nothing to do
        self.assertEqual([x.name for x in folder.path.iterdir()], ["results.json"])


class Records(unittest.TestCase):
    """The folder's record files, read and written whole."""

    def test_a_write_cut_off_half_way_leaves_the_previous_file_readable(self):
        path = Path(tempfile.mkdtemp()) / "results.json"
        nf.write_json(path, {"1": {"status": "merged"}})
        with cut_off():
            nf.write_json(path, {"1": {"status": "merged"}, "2": {"status": "running"}})
        self.assertEqual(json.loads(path.read_text()), {"1": {"status": "merged"}})
        self.assertEqual([x.name for x in path.parent.iterdir()], ["results.json"])

    def test_a_record_file_stays_readable_by_others_as_before(self):
        path = Path(tempfile.mkdtemp()) / "results.json"
        nf.write_json(path, {})
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_each_write_goes_through_a_temporary_file_of_its_own(self):
        path = Path(tempfile.mkdtemp()) / "results.json"
        real, used = os.replace, []

        def replace(src, dst):
            used.append(src)
            real(src, dst)

        with mock.patch.object(nf.night_folder.os, "replace", replace):
            nf.write_json(path, {"1": {}})
            nf.write_json(path, {"2": {}})
        self.assertEqual(len(set(used)), 2)
        self.assertEqual(json.loads(path.read_text()), {"2": {}})

    def test_a_snapshot_cut_off_half_way_leaves_the_previous_queue_readable(self):
        folder = nf.NightFolder(night_state({}))
        folder.write_snapshot({"tickets": [1]})
        with cut_off():
            folder.write_snapshot({"tickets": [1, 2]})
        self.assertEqual(folder.read_snapshot(), {"tickets": [1]})

    def test_a_fix_cut_off_half_way_leaves_the_previous_fix_readable(self):
        folder = nf.NightFolder(night_state({}))
        folder.write_fix({"status": "running"})
        with cut_off():
            folder.write_fix({"status": "open", "pr": "https://pr/1"})
        self.assertEqual(folder.read_fix(), {"status": "running"})

    def test_a_review_cut_off_half_way_leaves_the_previous_review_readable(self):
        folder = nf.NightFolder(night_state({}))
        folder.write_review("The review read the code.")
        with cut_off():
            folder.write_review("A longer review, cut off before its end.")
        self.assertEqual(folder.text(nf.REVIEW), "The review read the code.")

    def test_failing_checks_cut_off_half_way_leave_the_previous_ones_readable(self):
        folder = nf.NightFolder(night_state({}))
        folder.write_failing("lint fails", ["lint"])
        with cut_off():
            folder.write_failing("lint and unit fail", ["lint", "unit"])
        self.assertEqual(folder.read_failing_note(), "lint fails")

    def test_the_status_file_is_replaced_whole(self):
        path = Path(tempfile.mkdtemp()) / "results.json"
        nf.write_json(path, {"1": {}})
        nf.write_json(path, {"2": {}})
        self.assertEqual(json.loads(path.read_text()), {"2": {}})
        self.assertEqual(sorted(x.name for x in path.parent.iterdir()), ["results.json"])

    def test_the_review_its_fix_failing_checks_and_follow_ups(self):
        folder = nf.NightFolder(night_state({}))
        self.assertIsNone(folder.read_fix())
        folder.write_fix({"status": "running"})
        self.assertEqual(folder.read_fix(), {"status": "running"})
        folder.drop_fix()
        self.assertIsNone(folder.read_fix())
        folder.review_stopped("A note\n\n", "the cap")
        self.assertEqual(nf.read_night(folder.path).review, "A note\n\nReview stopped: the cap")
        self.assertEqual(folder.read_failing_note(), "")
        self.assertIsNone(folder.read_failing_checks())  # not recorded yet
        # the names are data next to the prose, so its wording may change (#322)
        folder.write_failing("Lint is red: lint (failure)\n", ["lint"])
        self.assertEqual(folder.read_failing_note(), "Lint is red: lint (failure)\n")
        self.assertEqual(folder.read_failing_checks(), {"lint"})
        folder.write_failing("", [])
        self.assertEqual(folder.read_failing_note(), "")
        self.assertEqual(folder.read_failing_checks(), set())  # recorded: nothing fails
        folder.add_follow_ups([{"title": "a"}])
        folder.add_follow_ups([])
        folder.add_follow_ups([{"title": "b"}])
        self.assertEqual(folder.read_follow_ups(), [{"title": "a"}, {"title": "b"}])

    def test_each_agent_run_file_names_its_ticket_and_step(self):
        folder = nf.NightFolder(night_state({}))
        folder.run_file(3, "ticket-review", "010203").write_text('{"total_cost_usd": 1.0}')
        folder.run_file("night", "review", "010204").write_text("not json")
        runs = folder.read_runs()
        self.assertEqual(
            [(r.key, r.kind, r.cost) for r in runs],
            [("3", "ticket-review", 1.0), ("night", "review", 0)],
        )
        self.assertEqual(folder.run_names(), [r.name for r in runs])

    def test_a_run_file_without_its_time_or_kind_still_reads(self):
        folder = nf.NightFolder(night_state({}, runs={"3-build.json": {}, "4.json": {}}))
        self.assertEqual([(r.key, r.kind) for r in folder.read_runs()], [("3", "build"), ("4", "")])


if __name__ == "__main__":
    unittest.main()
