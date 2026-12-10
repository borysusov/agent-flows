"""The night PR (#440): the night branch into the default branch, a draft opened once the
night's tickets end, its CI taken to green with a CI fix on red, never merged."""

import unittest
from unittest import mock

from fake_github import FakeGitHub
from fake_repo import cloned, commit, git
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


class Push(unittest.TestCase):
    def test_the_night_s_own_commits_go_straight_onto_the_night_branch(self):
        _, origin, top = cloned(self, {"app.js": "x = 1\n"}, push=(BASE,))
        git("fetch", "-q", "origin", cwd=top)
        git("switch", "-q", "--detach", f"origin/{BASE}", cwd=top)
        commit(top, {"app.js": "x = 2\n"}, "fix finding 1")
        commit(top, {"app.js": "x = 3\n"}, "fix finding 2")
        mine = git("rev-list", "--reverse", f"origin/{BASE}..HEAD", cwd=top).split()
        n = fix_night()
        n.flow.night_pr.push(top)
        self.assertEqual(git("rev-parse", BASE, cwd=origin), mine[-1])
        self.assertEqual(n.tickets.night["ownCommits"], mine)
        n.flow.night_pr.push(top)  # nothing new: nothing pushed, nothing kept twice
        self.assertEqual(n.tickets.night["ownCommits"], mine)


class ToGreen(unittest.TestCase):
    def setUp(self):
        self.n = fix_night()
        self.pr = self.n.flow.night_pr
        self.merging = self.n.flow.merging
        self.ticket = nf.Ticket("night", "wt", BASE, URL, "night-start-2026-12-06")
        self.fixes = nf.TicketFixes.of(self.n.of.cfg)
        self.pr.push = mock.Mock()
        self.merging.after_wait = mock.Mock(return_value={})

    def waits(self, *results):
        self.merging.wait_parked = mock.Mock(side_effect=list(results))

    def test_green_ends_it_unmerged(self):
        self.waits(nf.ci_wait.Green())
        self.pr.to_green(self.ticket, {}, self.fixes)
        self.merging.wait_parked.assert_called_once_with(self.ticket, False, None, merge=False)
        self.merging.after_wait.assert_not_called()

    def test_red_gets_a_ci_fix_on_the_night_branch_then_waits_again(self):
        red = nf.ci_wait.Red([{"name": "test"}])
        self.waits(red, nf.ci_wait.Green())
        self.pr.to_green(self.ticket, {"t": []}, self.fixes)
        self.merging.after_wait.assert_called_once_with(self.ticket, red, {"t": []}, self.fixes)
        self.pr.push.assert_called_once_with("wt")
        self.assertEqual(self.merging.wait_parked.call_args.args[1], True)  # a poll first

    def test_a_conflict_with_the_default_branch_stops_it_for_the_morning(self):
        self.waits(nf.ci_wait.Conflict())
        with self.assertRaises(nf.TicketStop) as stop:
            self.pr.to_green(self.ticket, {}, self.fixes)
        self.assertIn(f"{URL} conflicts with main", str(stop.exception))
        self.assertIn("/night-flow:morning", str(stop.exception))

    def test_red_with_a_failed_setup_gets_no_ci_fix(self):
        self.waits(nf.ci_wait.Red([{"name": "test"}]))
        with self.assertRaises(nf.TicketStop) as stop:
            self.pr.to_green(self.ticket, {}, self.fixes, no_fix="setup failed: npm ERR! 404")
        self.assertIn("CI red (test)", str(stop.exception))
        self.assertIn("setup failed: npm ERR! 404", str(stop.exception))
        self.merging.after_wait.assert_not_called()


if __name__ == "__main__":
    unittest.main()
