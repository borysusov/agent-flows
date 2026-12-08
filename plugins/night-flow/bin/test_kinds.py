"""Every kind a stop or gap is filed under has its gap entry."""

import json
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

    def test_every_stop_kind_has_its_gap_and_every_gap_is_a_stop_kind(self):
        self.assertEqual(list(nf.GAPS), list(nf.StopKind))
        for kind in ("closed", "test-wrong", "changed-by-person", "tests-changed"):
            self.assertIn(nf.StopKind(kind), nf.GAPS)

    def test_the_script_names_every_kind_by_its_stop_kind(self):
        source = "".join(p.read_text() for p in (HERE / "nightflow").rglob("*.py"))
        named = set(re.findall(r"StopKind\.(\w+)", source))
        self.assertGreater(len(named), 20)
        self.assertEqual(named - set(nf.StopKind.__members__), set())
        self.assertEqual(re.findall(r'Reason\(\s*"[\w-]+"', source), [])
        self.assertEqual(re.findall(r'kind="[\w-]+"', source), [])

    def test_a_kind_that_is_no_stop_kind_fails_at_once(self):
        with self.assertRaises(TypeError):
            nf.Reason("ci", "a plain string is no stop kind")
        with self.assertRaises(AttributeError):
            nf.StopKind.NO_SUCH_KIND  # noqa: B018

    def test_a_stop_kind_reads_as_its_plain_name_in_logs_and_json(self):
        folder = nf.NightFolder(night_state({}))
        nf.Say(mock.Mock(), folder, threading.Lock()).log("an event", kind=nf.StopKind.SLOW_CI)
        self.assertEqual(nf.read_log(folder.log)[-1].kind, "slow-ci")
        self.assertEqual(f"{nf.StopKind.NO_CHANGE}", "no-change")
        self.assertEqual(json.dumps({"kind": nf.StopKind.CI}), '{"kind": "ci"}')

    def test_a_test_guard_stop_blames_neither_side(self):
        check = nf.GAPS[nf.StopKind.TESTS_CHANGED].check
        self.assertIn("test writer's commit", check)
        self.assertIn("guard was wrong", check)
        self.assertIn("weakened", check)
