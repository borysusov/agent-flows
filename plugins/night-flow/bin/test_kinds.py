"""Every kind a stop or gap is filed under has its gap entry."""

import re
import threading
import unittest
from pathlib import Path
from unittest import mock

from fakes import (
    nf,
    night_state,
)

HERE = Path(__file__).resolve().parent


class KindGaps(unittest.TestCase):
    """Every kind the script gives has its gap."""

    def test_every_kind_the_script_gives_has_a_gap_entry(self):
        source = "".join(p.read_text() for p in (HERE / "nightflow").rglob("*.py"))
        given = set(re.findall(r'Reason\(\s*"([\w-]+)"', source))
        given |= set(re.findall(r'kind="([\w-]+)"', source))
        given |= set(re.findall(r'^KIND = "([\w-]+)"', source, re.M))  # a step's stop
        self.assertGreater(len(given), 20)
        self.assertEqual(given - set(nf.GAPS), set())
        for kind in ("closed", "test-wrong", "changed-by-person", "tests-changed"):
            self.assertIn(kind, nf.GAPS)
        # at night a typo'd kind never crashes: a stop goes under the catch-all, a line untagged
        self.assertEqual(nf.Reason("no-such-kind", "x").kind, "stop")
        folder = nf.NightFolder(night_state({}))
        nf.Say(mock.Mock(), folder, threading.Lock()).log("an event", kind="no-such-kind")
        self.assertIsNone(nf.read_log(folder.path)[-1].kind)

    def test_a_test_guard_stop_blames_neither_side(self):
        check = nf.GAPS["tests-changed"].check
        self.assertIn("test writer's commit", check)
        self.assertIn("guard was wrong", check)
        self.assertIn("weakened", check)
