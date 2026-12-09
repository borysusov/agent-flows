"""The findings module: where a review's findings point, and which ones a night fix really
fixed."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import commit, git, identity
from fakes import nf

DONE = {"status": "done", "message": "fixed 1", "left": []}
FINDINGS = ["api.js:3 PATCH mutates before validating (#3)"]


class LocatedFindings(unittest.TestCase):
    """A finding's `file:line` must be a real line in the worktree before a fix reads it."""

    def setUp(self):
        self.wt = Path(tempfile.mkdtemp())
        (self.wt / "src").mkdir()
        (self.wt / "src" / "sum.js").write_text("a\nb\nc\n")

    def test_real_lines_and_no_lines_are_kept_the_rest_dropped_with_their_pointer(self):
        findings = [
            "src/sum.js:3 spec: an empty list throws",
            "`src/sum.js:2-3` standards: a magic number",
            "no line named: the README is stale",
            "see https://example.com:8080/x, the docs",
            "src/sum.js:4 spec: past its end",
            "src/sum.js:0 spec: before its start",
            "src/gone.js:1 spec: no such file",
            "src/sum.js:1 and src/gone.js:2 together",
        ]
        kept, dropped = nf.located(self.wt, findings)
        self.assertEqual(kept, findings[:4])
        self.assertEqual(
            [p for p, _ in dropped],
            ["src/sum.js:4", "src/sum.js:0", "src/gone.js:1", "src/gone.js:2"],
        )
        self.assertEqual([f for _, f in dropped], findings[4:])

    def test_only_a_pointer_that_looks_like_a_file_is_checked(self):
        # a time, a port or a ratio is no file: the finding stays (#320)
        findings = [
            "the job runs at 12:30 and fails",
            "it calls localhost:3000 in the test",
            "the ratio 16:9 is hard-coded",
            "it posts to example.com:443 with no timeout",
            "the client dials api.internal:8080 by hand",
            "gone.js:1 names no file here, so it is no claim",
        ]
        self.assertEqual(nf.located(self.wt, findings), (findings, []))

    def test_a_bare_file_name_is_the_one_tracked_file_with_that_name(self):
        # `sum.js:3` for src/sum.js; a name two tracked files share points nowhere (#320)
        identity(self)
        (self.wt / "lib").mkdir()
        (self.wt / "lib" / "util.js").write_text("a\n")
        (self.wt / "src" / "util.js").write_text("a\n")
        git("init", "-q", cwd=self.wt)
        git("add", ".", cwd=self.wt)
        found = ["sum.js:3 spec: an empty list throws"]
        self.assertEqual(nf.located(self.wt, found), (found, []))
        past = ["sum.js:4 spec: past its end"]
        self.assertEqual(nf.located(self.wt, past), ([], [("sum.js:4", past[0])]))
        # a name two tracked files share names no one file: no claim to check
        shared = ["util.js:1 standards: two files"]
        self.assertEqual(nf.located(self.wt, shared), (shared, []))


class FixedFindings(unittest.TestCase):
    """#136: a night fix's finding counts as fixed only where its commits changed a file."""

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket("night", self.wt, "review-fix/2026-12-05-000000", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n"}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_a_finding_is_fixed_only_where_its_commits_changed_a_file_it_names(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "review fix 1")
        answer = {**DONE, "fixed": [{"finding": 1, "file": "app.js:1"}, {"finding": 2}]}
        findings = [*FINDINGS, "db.js:9 a leak"]
        self.assertEqual(nf.fixed(self.ticket, self.before, answer, findings), [1])


if __name__ == "__main__":
    unittest.main()
