"""Short text: a long reason cut at a word."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fakes import (
    fix_night,
    nf,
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
        n = fix_night()
        n.state, n.lock = Path(tempfile.mkdtemp()), threading.Lock()
        n.halt = lambda: (None, [])
        n.stop_night, n.finish = mock.Mock(), mock.Mock()
        n.crashed(RuntimeError(" ".join(f"word{i}" for i in range(200))))
        reason = n.stop_night.call_args.args[0]
        self.assertIn("unexpected error: …word", reason)
        self.assertNotIn("error: ord", reason)
