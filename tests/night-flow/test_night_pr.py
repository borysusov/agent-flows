"""The night PR (#440): the night branch into the default branch, a draft opened once the
night's tickets end, its CI taken to green with a CI fix on red through a PR of its own, never
merged."""

import unittest
from unittest import mock

from fake_github import FakeGitHub
from fakes import fix_night, nf

URL = "https://github.com/o/r/pull/50"
BASE = "night/2026-12-06"


class Open(unittest.TestCase):
    def test_an_open_night_pr_is_used_again(self):
        n = fix_night(github=FakeGitHub({"pr list": [{"url": URL}]}))
        self.assertEqual(n.flow.night_pr.open(), URL)
        self.assertEqual(n.github.sent("pr create"), [])
        self.assertEqual(n.tickets.night["nightPr"], {"url": URL})

    def test_with_none_open_it_opens_a_draft_into_the_default_branch(self):
        n = fix_night(github=FakeGitHub({"pr list": [], "pr create": URL}))
        self.assertEqual(n.flow.night_pr.open(), URL)
        (create,) = n.github.sent("pr create")
        self.assertIn("--draft", create)
        self.assertEqual(create[create.index("--base") + 1], "main")
        self.assertEqual(create[create.index("--head") + 1], BASE)
        self.assertTrue(create[create.index("--body") + 1].endswith(nf.ATTRIBUTION))
        (listed,) = n.github.sent("pr list")
        self.assertIn("--limit", listed)
        self.assertEqual(n.tickets.night["nightPr"], {"url": URL})


class ToGreen(unittest.TestCase):
    def setUp(self):
        self.n = fix_night()
        self.pr = self.n.flow.night_pr
        self.merging = self.n.flow.merging
        self.ticket = nf.Ticket("night", None, BASE, URL, "night-start-2026-12-06")
        self.fixes = nf.TicketFixes.of(self.n.of.cfg)
        self.merging.after_wait = mock.Mock(return_value={"t": [["x"]]})
        self.merging.run = mock.Mock(return_value="https://github.com/o/r/pull/51")

    def waits(self, *results):
        self.merging.wait_parked = mock.Mock(side_effect=list(results))

    def to_green(self, no_fix=None):
        with (
            mock.patch.object(nf.night_pr, "open_worktree") as opened,
            mock.patch.object(nf.night_pr, "run_setup", return_value=None),
            mock.patch.object(nf.process, "run", return_value=""),
        ):
            self.pr.to_green(self.ticket, {"t": []}, self.fixes, no_fix)
        return opened

    def test_green_ends_it_unmerged(self):
        self.waits(nf.ci_wait.Green())
        self.to_green()
        self.merging.wait_parked.assert_called_once_with(self.ticket, False, None, merge=False)
        self.merging.after_wait.assert_not_called()

    def test_merged_by_hand_meanwhile_ends_it_too(self):
        self.waits(nf.ci_wait.Merged())
        self.to_green()
        self.merging.wait_parked.assert_called_once()

    def test_red_gets_a_ci_fix_through_its_own_pr_into_the_night_branch(self):
        red = nf.ci_wait.Red([{"name": "test"}])
        self.waits(red, nf.ci_wait.Green())
        opened = self.to_green()
        # a review-fix branch from the night branch, in a worktree of its own
        wt, _, how, branch, start = opened.call_args.args
        self.assertEqual((how, start), ("-B", f"origin/{BASE}"))
        self.assertTrue(branch.startswith("review-fix/2026-12-06-ci-"))
        fix, got, tests, fixes = self.merging.after_wait.call_args.args
        self.assertEqual((fix.worktree, fix.branch, fix.pr), (wt, branch, URL))
        self.assertEqual((got, tests, fixes), (red, {"t": []}, self.fixes))
        # its commits reach the night branch only through its PR, merged after its CI
        fix, draft, tests, fixes = self.merging.run.call_args.args
        self.assertEqual((fix.branch, fix.pr, tests), (branch, None, {"t": [["x"]]}))
        self.assertIn(URL, draft.title)
        self.assertEqual(self.merging.wait_parked.call_args.args[1], True)  # a poll first

    def test_a_conflict_with_the_default_branch_stops_it_for_the_morning(self):
        self.waits(nf.ci_wait.Conflict())
        with self.assertRaises(nf.TicketStop) as stop:
            self.to_green()
        self.assertIn(f"{URL} conflicts with main", str(stop.exception))
        self.assertIn("/night-flow:morning", str(stop.exception))

    def test_red_with_a_failed_setup_gets_no_ci_fix(self):
        self.waits(nf.ci_wait.Red([{"name": "test"}]))
        with self.assertRaises(nf.TicketStop) as stop:
            self.to_green(no_fix="setup failed: npm ERR! 404")
        self.assertIn("CI red (test)", str(stop.exception))
        self.assertIn("setup failed: npm ERR! 404", str(stop.exception))
        self.merging.after_wait.assert_not_called()

    def test_a_ci_fix_s_worktree_whose_setup_fails_stops_it(self):
        self.waits(nf.ci_wait.Red([{"name": "test"}]))
        setup = nf.Reason(nf.StopKind.SETUP, "setup failed: npm ERR! 404")
        with (
            mock.patch.object(nf.night_pr, "open_worktree"),
            mock.patch.object(nf.night_pr, "run_setup", return_value=setup),
            mock.patch.object(nf.process, "run", return_value=""),
            self.assertRaises(nf.TicketStop) as stop,
        ):
            self.pr.to_green(self.ticket, {}, self.fixes)
        self.assertIn("setup failed: npm ERR! 404", str(stop.exception))
        self.merging.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
