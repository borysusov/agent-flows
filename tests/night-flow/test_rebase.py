"""The rebase step's verify: given a branch's worktree, the state before and an answer, the
problem it reports, or none; and its work through run_step."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from fake_repo import BINARY, NEW_TEST, OLD_TEST, commit, git, identity
from fakes import PLUGIN, nf

rebase = nf.rebase

TEST = "test/app.test.js"
DONE = {"status": "done", "message": "ok"}


class RebaseVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        start = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, start)
        git("switch", "-qc", "other", "HEAD~1", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 3\n"}, "other")
        git("switch", "-q", "-", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 2\n"}, "mine")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_a_rebase_that_keeps_every_commit_is_no_problem(self):
        git("rebase", "-q", "-X", "theirs", "other", cwd=self.wt)
        self.assertIsNone(rebase.verify(self.ticket, self.before, DONE))

    def test_a_rebase_that_drops_a_ticket_commit_stops_naming_it(self):
        git("rebase", "-q", "-X", "ours", "other", cwd=self.wt)  # "mine" resolves to nothing
        problem = rebase.verify(self.ticket, self.before, DONE)
        self.assertEqual(
            (problem.kind, str(problem)),
            ("rebase", "the rebase agent dropped the branch's commits: mine"),
        )

    def test_a_commit_git_drops_because_the_night_branch_has_its_change_is_no_problem(self):
        # #484 L12: the night branch already holds "mine"'s change, so git drops it as empty
        git("switch", "-q", "other", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 2\n"}, "the same change, by another ticket")
        git("switch", "-q", "-", cwd=self.wt)
        subprocess.run(["git", "rebase", "other"], cwd=self.wt, capture_output=True, check=False)
        self.assertNotIn("mine", git("log", "--format=%s", cwd=self.wt))
        self.assertIsNone(rebase.verify(self.ticket, self.before, DONE))

    def test_its_brief_names_the_rebase_the_script_started_and_its_conflicts(self):
        ticket = nf.Ticket(4, self.wt, "ticket/4-x", None)
        brief = rebase.brief(ticket, onto="origin/night/x", conflicts=["app.js", "b.js"])
        line = (
            "night-flow started rebasing this branch (ticket/4-x) onto origin/night/x; it "
            "stopped on conflicts in: app.js, b.js."
        )
        self.assertEqual(brief, nf.Brief("rebase", line, {}))

    def test_its_skill_runs_fast_checks_only_and_leaves_the_shared_rules_to_others(self):
        text = (PLUGIN / "skills" / "rebase" / "SKILL.md").read_text()
        for kept in ("keeping the intent of both sides", "run the fast checks", "--abort"):
            self.assertIn(kept, text)
        self.assertIn(nf.handoff("review-findings"), text)  # context for a later rebase
        for repeated in ("followUps", "$TMPDIR", "already-failing.md", "full suite", "e2e"):
            self.assertNotIn(repeated, text)

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            self.assertEqual((kind, schema), ("rebase", nf.STATUS_SCHEMA))
            self.assertTrue(prompt.startswith("/night-flow:rebase 1\n\nnight-flow started"), prompt)
            if edit:
                edit(wt)
            return answer or DONE

        facts = {"onto": "other", "conflicts": ["app.js"]}
        return nf.run_step(ask, rebase, self.ticket, tests=self.tests, facts=facts)

    def conflict(self, wt):
        subprocess.run(["git", "rebase", "other"], cwd=wt, capture_output=True, check=False)

    def test_a_rebase_left_unfinished_is_aborted(self):
        # moved from the old per-step tests
        problem = self.run_step(self.conflict, {"status": "blocked", "message": "no"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("rebase", "the rebase agent says blocked: no")
        )
        self.assertFalse((self.wt / ".git" / "rebase-merge").exists())
        self.assertFalse((self.wt / ".git" / "rebase-apply").exists())
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.wt), self.before)

    def test_done_on_an_unfinished_rebase_is_aborted_too(self):
        self.assertIsNone(self.run_step(self.conflict).problem)
        self.assertFalse((self.wt / ".git" / "rebase-merge").exists())

    def test_a_deleted_test_writer_line_stops_naming_the_file(self):
        drop = NEW_TEST.replace("  expect(sum(1, 2)).toBe(3)\n", "")
        problem = self.run_step(
            lambda wt: commit(wt, {TEST: OLD_TEST + "\n" + drop}, "rebase")
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(f"the rebase agent changed the acceptance tests: {TEST}", str(problem))


class RebaseTheScriptStarted(unittest.TestCase):
    """The script started the rebase, and it stopped on the test writer's own commit: the
    guard still reads the test writer's lines from the branch as it was."""

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", "-b", "night", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST}, "base")
        git("switch", "-qc", "ticket/1-x", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, "night")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)
        git("switch", "-q", "night", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST + "\nit('other')\n"}, "sibling")
        git("switch", "-q", "ticket/1-x", cwd=self.wt)
        subprocess.run(["git", "rebase", "night"], cwd=self.wt, capture_output=True, check=False)

    def test_a_resolution_that_drops_a_test_writer_line_stops(self):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            (wt / TEST).write_text(OLD_TEST + "\nit('other')\n")  # kept only the night's side
            git("add", "-A", cwd=wt)
            subprocess.run(
                ["git", "rebase", "--continue"], cwd=wt, capture_output=True, check=False
            )
            return DONE

        facts = {"onto": "night", "conflicts": [TEST]}
        problem = nf.run_step(ask, rebase, self.ticket, tests=self.tests, facts=facts).problem
        self.assertEqual(problem.kind, "tests-changed")


class HeldChanges(unittest.TestCase):
    """#484 L12: whether HEAD already holds a commit's change, on a real repo."""

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.py": "x = 1\n\n\n"}, "base")

    def head(self):
        return git("rev-parse", "HEAD", cwd=self.wt)

    def test_a_change_above_trailing_blank_lines_is_held_by_its_own_commit(self):
        commit(self.wt, {"app.py": "x = 2\n\n\n"}, "change")
        self.assertTrue(nf.holds_change(self.wt, self.head()))

    def test_an_added_binary_file_is_held_by_its_own_commit(self):
        commit(self.wt, {"logo.bin": BINARY}, "logo")
        self.assertTrue(nf.holds_change(self.wt, self.head()))

    def test_a_change_head_undid_is_not_held(self):
        commit(self.wt, {"app.py": "x = 2\n\n\n"}, "change")
        change = self.head()
        commit(self.wt, {"app.py": "x = 3\n\n\n"}, "later")
        self.assertFalse(nf.holds_change(self.wt, change))

    def test_a_merge_commit_is_not_held(self):
        git("switch", "-qc", "side", cwd=self.wt)
        commit(self.wt, {"b.py": "y = 1\n"}, "side")
        git("switch", "-q", "-", cwd=self.wt)
        commit(self.wt, {"c.py": "z = 1\n"}, "main")
        git("merge", "-q", "--no-edit", "side", cwd=self.wt)
        self.assertFalse(nf.holds_change(self.wt, self.head()))

    def test_a_commit_with_an_empty_subject_is_read(self):
        (self.wt / "app.py").write_text("x = 5\n")
        git("commit", "-qam", "", "--allow-empty-message", cwd=self.wt)
        self.assertEqual(rebase.commits_of(self.wt, "HEAD~1..HEAD"), [(self.head(), "")])


if __name__ == "__main__":
    unittest.main()
