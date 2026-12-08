"""The night's queue: how often it reads GitHub."""

import unittest

from fakes import (
    patch_all,
    queue_night,
)


class FewerGitHubCalls(unittest.TestCase):
    def test_new_issues_every_few_minutes_and_the_queue_only_when_a_slot_frees(self):
        n = queue_night([1, 2, 3])
        reads = []
        candidates = n.queue.candidates
        n.queue.candidates = lambda ts: reads.append(1) or candidates(ts)
        with patch_all("POLL", 0.01):
            n.run()  # cap 1, each ticket 0.2 s: about 60 polls
        # not the default branch's last CI run (#254)
        self.assertEqual(len(n.github.sent("issue")), 1)
        self.assertLessEqual(len(reads), 4)  # the start, and once after each ticket ends

    def test_the_new_issue_check_reads_the_snapshot_s_queue_limit(self):
        n = queue_night([1])
        with (
            patch_all("POLL", 0.01),
            patch_all("QUEUE_LIMIT", 7),
        ):
            n.run()
        new_issues = [a for a in n.github.calls if "--search" in a]
        self.assertEqual(len(new_issues), 1)
        self.assertEqual(new_issues[0][new_issues[0].index("--limit") + 1], "7")
