"""Opening a night: the checks branch protection adds, and the failures before tonight."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeGitHub, nf, night_of

PROTECTION = "api repos/o/r/branches/night/2026-12-06/protection/required_status_checks"


def opener(github, **of):
    """A NightOpen of its own on `github`, its log lines in .lines."""
    lines = []
    say = mock.Mock(log=lambda msg, *a, **k: lines.append(msg))
    folder = nf.NightFolder(Path(tempfile.mkdtemp()))
    o = nf.NightOpen(say, nf.View(live=False), github, folder, night_of(**of))
    o.lines = lines
    return o


class Protection(unittest.TestCase):
    """#106: classic branch protection's checks join a ruleset's, never the owner's list."""

    def test_its_checks_join_the_ruleset_s(self):
        o = opener(FakeGitHub({PROTECTION: {"contexts": ["e2e"]}}), requiredChecks=["test"])
        o.protection()
        self.assertEqual(o.of.cfg["requiredChecks"], ["e2e", "test"])
        self.assertEqual(o.of.sources["requiredChecks"], "ruleset, branch protection")
        self.assertEqual(o.lines, ["branch protection on night/2026-12-06 requires: e2e"])

    def test_the_owner_s_own_list_stays_as_it_is(self):
        sources = {**dict.fromkeys(nf.DEFAULTS, "default"), "requiredChecks": "per-repo"}
        github = FakeGitHub({PROTECTION: {"contexts": ["e2e"]}})
        o = opener(github, sources=sources, requiredChecks=["test"])
        o.protection()
        self.assertEqual(o.of.cfg["requiredChecks"], ["test"])
        self.assertEqual(o.lines, [])

    def test_checks_the_ruleset_already_requires_change_nothing(self):
        o = opener(FakeGitHub({PROTECTION: {"contexts": ["test"]}}), requiredChecks=["test"])
        o.protection()
        self.assertEqual(o.of.sources["requiredChecks"], "default")
        self.assertEqual(o.lines, [])


class KnownFailures(unittest.TestCase):
    """#254: what already fails on the default branch, for every agent."""

    def test_github_not_answering_lists_nothing(self):
        o = opener(FakeGitHub({"run list": RuntimeError("gh run list failed: HTTP 502")}))
        o.known_failures()
        self.assertEqual(o.folder.known_failures(), "")
        self.assertEqual(
            o.lines, ["the last CI run on main is unknown: gh run list failed: HTTP 502"]
        )


if __name__ == "__main__":
    unittest.main()
