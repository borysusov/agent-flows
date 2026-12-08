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


def git_with(tag=True, branch=True):
    """A fake process.run for open(): the night branch on origin if `branch`, its start tag if
    `tag`; it records each command in .calls."""
    calls = []

    def run(*cmd, cwd=None):
        calls.append(cmd)
        if cmd[:3] == ("git", "ls-remote", "--heads"):
            return "abc refs/heads/night/2026-12-06" if branch else ""
        if cmd[:3] == ("git", "rev-parse", "--verify"):
            if not tag:
                raise RuntimeError("fatal: Needed a single revision")
            return "abc"
        return "abc"

    run.calls = calls
    return run


class OpenTheNight(unittest.TestCase):
    """What open() checks before any ticket (#322)."""

    def open(self, run, snapshot=None):
        o = opener(FakeGitHub({"issue list": []}))
        if snapshot is not None:
            (o.folder.path / "snapshot.json").write_text(snapshot)
        with (
            mock.patch.object(nf.process, "run", run),
            mock.patch.object(nf.night_open, "exclude_night_folder"),
        ):
            return o, o.open()

    def test_a_reused_night_branch_without_its_start_tag_stops_before_any_ticket(self):
        with self.assertRaises(SystemExit) as e:
            self.open(git_with(tag=False))
        self.assertEqual(
            str(e.exception.code),
            "STOP: tag night-start-2026-12-06 is missing, though night/2026-12-06 exists: the "
            "night's review would have no start to diff from. Push the tag at the commit "
            "night/2026-12-06 started from, or delete night/2026-12-06 to start the night afresh",
        )

    def test_a_reused_night_branch_with_its_tag_opens(self):
        o, snap = self.open(git_with())
        self.assertEqual(snap["tickets"], [])
        self.assertIn("reusing night/2026-12-06", o.lines)

    def test_a_new_night_branch_gets_its_tag_and_checks_nothing(self):
        run = git_with(tag=False, branch=False)
        self.open(run)
        self.assertNotIn("--verify", [c[2] for c in run.calls if len(c) > 2])

    def test_a_queue_snapshot_that_cant_be_read_stops_before_any_ticket(self):
        # e.g. a crash while it was written: an empty queue would end the night with nothing
        for text in ("", "{not json"):
            with self.assertRaises(SystemExit) as e:
                self.open(git_with(), snapshot=text)
            self.assertIn("STOP: the night's queue (", str(e.exception.code), text)
            self.assertIn("snapshot.json) can't be read", str(e.exception.code), text)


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
