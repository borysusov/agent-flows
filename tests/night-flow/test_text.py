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
    """A step's name on the board says it as the agent's messages do."""

    def test_the_ci_fix_keeps_ci_in_capitals(self):
        self.assertEqual(nf.step_name(1, "ci-fix"), "CI fix")
        self.assertEqual(nf.step_name("night", "ci-fix"), "CI fix")
        self.assertEqual(nf.step_name(1, "review-fix"), "review fix")
        self.assertEqual(nf.step_name(1, "review"), "ticket review")


if __name__ == "__main__":
    unittest.main()
