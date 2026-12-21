"""The new code's whole night (`night-flow start --v2`) on the fake GitHub: one ticket's happy
path from the start checks to its merge into the night branch, and report.md."""

import unittest

from fake_outside import night_v2, ticket_prs


class OneTicketMerges(unittest.TestCase):
    def test_one_ticket_merges_into_the_night_branch_through_a_pr(self):
        night = night_v2(self)
        self.assertEqual(night.code, 0)
        (pr,) = ticket_prs(night.world)
        self.assertEqual((pr["head"], pr["base"]), ("ticket/1", "night/2026-12-21"))
        self.assertIsNotNone(pr["merged"])
        night_branch = night.world.origin.sha("night/2026-12-21")
        files = night.world.origin.git("ls-tree", "-r", "--name-only", night_branch).stdout
        self.assertIn("src/t1.js", files.split())
        self.assertIn("test/t1.test.js", files.split())

    def test_the_report_says_the_ticket_merged(self):
        night = night_v2(self)
        self.assertIn("#1", night.report)
        self.assertIn("merged", night.report)
        self.assertIn("https://github.com/o/app/pull/", night.report)

    def test_the_agents_run_in_order_through_the_skills(self):
        night = night_v2(self)
        prompts = [a.prompt.split("\n")[0] for a in night.fake.asked]
        ticket = ["/night-flow:tests 1", "/night-flow:ticket 1", "/night-flow:ticket-review 1"]
        self.assertEqual(prompts, [*ticket, "/night-flow:review 2026-12-21"])

    def test_each_event_is_one_line_on_the_terminal_then_the_report_path(self):
        night = night_v2(self)
        events = (night.folder / "events.jsonl").read_text().splitlines()
        *said, last = night.lines
        self.assertEqual(len(events), len(said))
        self.assertIn("night PR green", said[-2])
        self.assertIn("night ended", said[-1])
        self.assertTrue(last.endswith("report.md"))


if __name__ == "__main__":
    unittest.main()
