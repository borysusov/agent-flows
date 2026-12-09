"""The night's queue: how often it reads GitHub."""

import unittest
from unittest import mock

from fakes import nf, queue_night


class FewerGitHubCalls(unittest.TestCase):
    def test_new_issues_every_few_minutes_and_the_queue_only_when_a_slot_frees(self):
        n = queue_night([1, 2, 3])
        reads = []
        candidates = n.queue.candidates
        n.queue.candidates = lambda ts: reads.append(1) or candidates(ts)
        with mock.patch.object(nf.night_queue, "POLL", 0.01):
            n.flow.run()  # cap 1, each ticket 0.2 s: about 60 polls
        # not the default branch's last CI run (#254)
        self.assertEqual(len(n.github.sent("issue")), 1)
        self.assertLessEqual(len(reads), 4)  # the start, and once after each ticket ends

    def test_the_new_issue_check_reads_the_snapshot_s_queue_limit(self):
        n = queue_night([1])
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.night_queue, "QUEUE_LIMIT", 7),
        ):
            n.flow.run()
        new_issues = [a for a in n.github.calls if "--search" in a]
        self.assertEqual(len(new_issues), 1)
        self.assertEqual(new_issues[0][new_issues[0].index("--limit") + 1], "7")


class Lanes(unittest.TestCase):
    def test_two_unlabelled_tickets_start_together_under_cap_2(self):
        n = queue_night([1, 2])  # its fake tickets carry no lane:* label
        n.queue.cap = 2
        with mock.patch.object(nf.night_queue, "POLL", 0.01):
            n.flow.run()  # each ticket 0.2 s
        # one after another, the second would start once the first's 0.2 s build ended
        self.assertLess(abs(n.started[1] - n.started[2]), 0.2)


if __name__ == "__main__":
    unittest.main()
