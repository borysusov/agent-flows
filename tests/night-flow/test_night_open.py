"""Opening a night: the checks branch protection adds, the failures before tonight, and a moved
tag that neither the night nor its review fetches (#387)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub
from fake_repo import commit, git, identity
from fakes import nf, night_of, parts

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
    """#106: classic branch protection's checks join a ruleset's and the owner's list."""

    def test_its_checks_join_the_ruleset_s(self):
        sources = {**dict.fromkeys(nf.DEFAULTS, "default"), "requiredChecks": "ruleset"}
        github = FakeGitHub({PROTECTION: {"contexts": ["e2e"]}})
        o = opener(github, sources=sources, requiredChecks=["test"])
        o.protection()
        self.assertEqual(o.of.cfg["requiredChecks"], ["e2e", "test"])
        self.assertEqual(o.of.sources["requiredChecks"], "ruleset, branch protection")
        self.assertEqual(o.lines, ["branch protection on night/2026-12-06 requires: e2e"])

    def test_its_checks_join_the_owner_s_list(self):
        # GitHub refuses a merge without them, whatever the per-repo file names
        sources = {**dict.fromkeys(nf.DEFAULTS, "default"), "requiredChecks": "per-repo"}
        github = FakeGitHub({PROTECTION: {"contexts": ["e2e"]}})
        o = opener(github, sources=sources, requiredChecks=["test"])
        o.protection()
        self.assertEqual(o.of.cfg["requiredChecks"], ["e2e", "test"])
        self.assertEqual(o.of.sources["requiredChecks"], "per-repo, branch protection")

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

    def open(self, run, snapshot=None, results=None):
        o = opener(FakeGitHub({"issue list": []}))
        if snapshot is not None:
            (o.folder.path / "snapshot.json").write_text(snapshot)
        if results is not None:
            o.folder.results.write_text(results)
        with (
            mock.patch.object(nf.process, "run", run),
            mock.patch.object(nf.night_open, "exclude_worktree_extras"),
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
        o, snap = self.open(git_with(), snapshot='{"tickets": []}')
        self.assertEqual(snap["tickets"], [])
        self.assertIn("reusing night/2026-12-06", o.lines)

    def test_a_new_night_branch_gets_its_tag_and_checks_nothing(self):
        run = git_with(tag=False, branch=False)
        self.open(run)
        self.assertNotIn("--verify", [c[2] for c in run.calls if len(c) > 2])

    def test_a_started_night_whose_snapshot_is_gone_stops_instead_of_reading_a_new_queue(self):
        # its night branch, or a Ticket in its results, says it started: tonight's queue is lost,
        # not new
        records = '{"1": {"status": "running"}}'
        started = {
            "reused branch": (git_with(), None),
            "results": (git_with(branch=False), records),
        }
        for case, (run, results) in started.items():
            with self.assertRaises(SystemExit) as e:
                self.open(run, results=results)
            self.assertIn("snapshot.json) is missing", str(e.exception.code), case)
            self.assertIn("`night-flow start --v1` starts a new night", str(e.exception.code), case)

    def test_a_new_night_with_only_its_pid_recorded_reads_its_queue(self):
        # the pid is written before the preflight: it is no ticket record
        _, snap = self.open(git_with(tag=False, branch=False), results='{"_night": {"pid": 1}}')
        self.assertEqual(snap["tickets"], [])

    def test_a_queue_snapshot_that_cant_be_read_stops_before_any_ticket(self):
        # e.g. a crash while it was written: an empty queue would end the night with nothing
        for text in ("", "{not json"):
            with self.assertRaises(SystemExit) as e:
                self.open(git_with(), snapshot=text)
            self.assertIn("STOP: the night's queue (", str(e.exception.code), text)
            self.assertIn("snapshot.json) is missing or can't be read", str(e.exception.code), text)


class AMovedTag(unittest.TestCase):
    """#387: a tag of the owner's that moved on GitHub is none of the night's business."""

    def setUp(self):
        identity(self)
        top = Path(tempfile.mkdtemp())
        origin, self.clone, other = top / "origin.git", top / "clone", top / "other"
        git("init", "-q", "--bare", str(origin), cwd=top)
        git("clone", "-q", str(origin), str(other), cwd=top)
        commit(other, {"a": "1\n"}, "one")
        git("tag", "v1", cwd=other)
        git("tag", "night-start-2026-12-06", cwd=other)
        git(
            "push",
            "-q",
            "origin",
            "HEAD:refs/heads/main",
            "HEAD:refs/heads/night/2026-12-06",
            "--tags",
            cwd=other,
        )
        self.night = git("rev-parse", "HEAD", cwd=other)  # where the night branch is on origin
        git("clone", "-q", str(origin), str(self.clone), cwd=top)
        commit(other, {"a": "2\n"}, "two")
        git("tag", "-f", "v1", cwd=other)  # v1 moves on origin; the clone still has the old one
        git("push", "-qf", "origin", "v1", cwd=other)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.clone)

    def test_the_night_opens(self):
        o = opener(FakeGitHub({"issue list": []}))
        (o.folder.path / "snapshot.json").write_text('{"tickets": []}')
        with mock.patch.object(nf.night_open, "exclude_worktree_extras"):
            o.open()
        self.assertIn("reusing night/2026-12-06", o.lines)

    def test_the_night_review_opens_its_worktree(self):
        with mock.patch.object(nf.review_flow, "exclude_worktree_extras"):
            wt = parts().flow.review_flow.open_night_worktree()
        self.assertEqual(git("rev-parse", "HEAD", cwd=wt), self.night)


class AtomicOpen(unittest.TestCase):
    """L8 of #484: the night branch and its start tag land on GitHub together, or neither."""

    def test_a_refused_night_branch_leaves_no_start_tag(self):
        identity(self)
        top = Path(tempfile.mkdtemp())
        origin, clone = top / "origin.git", top / "clone"
        git("init", "-q", "--bare", "-b", "main", str(origin), cwd=top)
        git("clone", "-q", str(origin), str(clone), cwd=top)
        commit(clone, {"a": "1\n"}, "one")
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=clone)
        hook = origin / "hooks" / "update"  # refuses one ref, as a branch rule does
        hook.write_text('#!/bin/sh\ncase "$1" in refs/heads/night/*) exit 1;; esac\n')
        hook.chmod(0o755)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(clone)
        o = opener(FakeGitHub({"issue list": []}))
        with self.assertRaises(RuntimeError):
            o.open()
        self.assertEqual(git("ls-remote", "--tags", "origin", cwd=clone), "")


class KnownFailures(unittest.TestCase):
    """#254: what already fails on the default branch, for every agent."""

    def test_a_resumed_night_keeps_what_failed_when_it_first_opened(self):
        # a check that went red on main after the night began is no failure "before the night"
        runs = [
            {"databaseId": 1, "headSha": "abc1234", "status": "completed", "conclusion": "failure"}
        ]
        o = opener(FakeGitHub({"run list": runs, "run view": {"jobs": [{"name": "e2e"}]}}))
        o.folder.write_failing("", [])  # the first open: nothing failed
        o.known_failures()
        self.assertEqual(o.folder.read_failing_checks(), set())
        self.assertEqual(o.github.calls, [])

    def test_the_preflight_s_read_is_used_not_read_again(self):
        # `start` read the default branch's CI in its preflight: once is enough
        o = opener(FakeGitHub({"run list": RuntimeError("read twice")}))
        found = nf.Preflight([], [], 1, [], [], known=[("e2e", "failure")])
        with mock.patch.object(nf.night_open, "run_preflight", lambda *a: found):
            o.preflight()
        o.known_failures()
        self.assertEqual(o.folder.read_failing_checks(), {"e2e"})
        self.assertEqual(o.github.calls, [])

    def test_github_not_answering_lists_nothing(self):
        o = opener(FakeGitHub({"run list": RuntimeError("gh run list failed: HTTP 502")}))
        o.known_failures()
        self.assertEqual(o.folder.read_failing_note(), "")
        self.assertIsNone(o.folder.read_failing_checks())  # a resumed night asks again
        self.assertEqual(
            o.lines, ["the last CI run on main is unknown: gh run list failed: HTTP 502"]
        )


if __name__ == "__main__":
    unittest.main()
