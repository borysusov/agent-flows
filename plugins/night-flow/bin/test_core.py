"""The constants every module shares: the poll interval and the handoff files."""

import os
import re
import unittest
from unittest import mock

from fakes import HERE, load, nf


class Constants(unittest.TestCase):
    def test_default_poll_is_10_and_env_overrides(self):
        path = HERE / "nightflow" / "core.py"
        with mock.patch.dict(os.environ):
            os.environ.pop("NIGHT_FLOW_POLL", None)
            self.assertEqual(load("nf_default", path).POLL, 10)
            os.environ["NIGHT_FLOW_POLL"] = "3"
            self.assertEqual(load("nf_env", path).POLL, 3)

    def test_every_handoff_file_a_skill_names_is_in_the_list(self):
        named = set()
        for skill in (HERE.parent / "skills").rglob("*.md"):
            # a worktree's .night-flow/<file>; ~/.night-flow/ is the home folder, not a handoff
            named |= set(re.findall(r"(?<![~\w/])\.night-flow/([\w.-]+)", skill.read_text()))
        # and the rules the script adds to every night agent's prompt (#208)
        named |= set(re.findall(r"\.night-flow/([\w.-]+)", nf.NIGHT_RULES))
        self.assertGreater(len(named), 10)
        self.assertEqual(named - set(nf.HANDOFF.values()), set())
