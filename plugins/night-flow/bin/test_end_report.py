"""A night's end: whether its branch is on the default branch, and the exit code."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub
from fakes import nf, night_of


def end_report():
    """An EndReport of its own, its log lines in .lines."""
    lines = []
    say = mock.Mock(log=lambda msg, *a, **k: lines.append(msg))
    folder = nf.NightFolder(Path(tempfile.mkdtemp()))
    end = nf.EndReport(say, nf.View(live=False), FakeGitHub(), folder, night_of(), None)
    end.lines = lines
    return end


class BranchState(unittest.TestCase):
    """#120: a night branch git can't place is said in the log, and nothing is recorded."""

    def test_an_unknown_branch_state_is_logged_not_recorded(self):
        end = end_report()
        tickets = nf.Tickets({"1": {"status": "merged"}})
        failed = mock.Mock(side_effect=RuntimeError("git merge-base failed"))
        with mock.patch.object(nf.end_report, "branch_state", failed):
            end.branch_state(tickets)
        self.assertEqual(
            end.lines, ["can't tell if night/2026-12-06 is on main: git merge-base failed"]
        )
        self.assertNotIn("nightBranch", tickets.night)


if __name__ == "__main__":
    unittest.main()
