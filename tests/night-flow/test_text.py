"""Short text: a long reason cut at a word."""

import unittest
from unittest import mock

from fakes import (
    nf,
    night,
)


class Clip(unittest.TestCase):
    """#196: a long text cut for a reason keeps its end, from a word or line boundary on."""

    def test_short_text_is_kept(self):
        self.assertEqual(nf.clip("a short reason"), "a short reason")

    def test_a_cut_starts_at_a_whole_word_and_is_marked(self):
        self.assertEqual(nf.clip("alpha beta gamma delta", 12), "…gamma delta")
        self.assertEqual(nf.clip("alpha beta\ngamma delta", 13), "…gamma delta")
        self.assertEqual(nf.clip("alpha beta gamma delta", 11), "…delta")

    def test_one_long_word_is_cut_where_it_must(self):
        self.assertEqual(nf.clip("x" * 20, 5), "…xxxx")

    def test_a_crash_reason_keeps_whole_words(self):
        n = night()
        n.halt = lambda: (None, [])
        n.parts.stops.stop_night, n.parts.flow.end = mock.Mock(), mock.Mock()
        n.crashed(RuntimeError(" ".join(f"word{i}" for i in range(200))))
        reason = n.parts.stops.stop_night.call_args.args[0]
        self.assertIn("unexpected error: …word", reason)
        self.assertNotIn("error: ord", reason)


class StepName(unittest.TestCase):
    """#425: each agent's step by what it is, as the board, night.log and the report name it."""

    def test_the_code_agent_is_never_build(self):
        self.assertEqual(nf.step_name(1, "build"), "code agent")
        self.assertEqual(nf.step_name("1", "build"), "code agent")  # a report's key

    def test_every_step_reads_the_same_way(self):
        names = {
            k: nf.step_name(1, k)
            for k in ("tests", "build", "ticket-review", "review-fix", "ci-fix", "rebase")
        }
        self.assertEqual(
            names,
            {
                "tests": "test agent",
                "build": "code agent",
                "ticket-review": "ticket review agent",
                "review-fix": "review fix agent",
                "ci-fix": "CI fix agent",
                "rebase": "rebase agent",
            },
        )
        self.assertEqual(nf.step_name("night", "night-review"), "night review agent")
        self.assertEqual(nf.step_name("night", "night-fix"), "night fix agent")

    def test_a_run_from_an_older_version_keeps_reading(self):
        self.assertEqual(nf.step_name(1, "review"), "ticket review agent")
        self.assertEqual(nf.step_name("1", "review"), "ticket review agent")
        self.assertEqual(nf.step_name("night", "review"), "night review agent")
        self.assertEqual(nf.step_name(1, "fix"), "fix agent")


if __name__ == "__main__":
    unittest.main()
