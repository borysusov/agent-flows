"""The test guard: the test writer's lines that no later agent may change (#101)."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import (
    GO_DJANGO_JEST_TEST_PATHS,
    NEW_TEST,
    OLD_TEST,
    commit,
    fix_night,
    git,
    identity,
    nf,
    night_state,
)


class TestFiles(unittest.TestCase):
    """The one rule for a file that holds tests, or the support they share (#321)."""

    def test_test_files_and_their_support_files_are_tests(self):
        for path in (
            "test/app.test.js",
            "src/sum.spec.ts",
            "pkg/test_sum.py",
            "conftest.py",
            "pkg/conftest.py",
            "playwright.config.ts",
            "web/vitest.config.mts",
            "jest.config.js",
            "cypress.config.ts",
            "cypress/support/commands.js",
            "fixtures/users.json",
            "src/__fixtures__/page.html",
            "src/__mocks__/api.js",
            *GO_DJANGO_JEST_TEST_PATHS,
        ):
            self.assertTrue(nf.is_test(path), path)

    def test_code_and_other_config_are_not(self):
        for path in (
            "app.js",
            "src/contest.py",
            "app/mytests.py",
            "src/snapshot.ts",
            "vite.config.ts",
            "package.json",
            "src/testing.js",
            ".github/workflows/ci.yml",
        ):
            self.assertFalse(nf.is_test(path), path)


class TestGuard(unittest.TestCase):
    """#101: the guard protects exactly the lines the test writer's commit added; every other
    line, in the same file too, the builder may change. A real repo in a temp dir."""

    FILE = "test/app.test.js"

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=self.wt)
        (self.wt / ".git" / "info" / "exclude").write_text(".night-flow/\n")
        (self.wt / ".night-flow").mkdir()
        commit(self.wt, {"app.js": "x = 1\n", self.FILE: OLD_TEST}, "base")
        self.start = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {self.FILE: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.head = git("rev-parse", "HEAD", cwd=self.wt)
        self.protected = nf.added_lines(self.wt, self.start)
        self.n = fix_night(state=self.wt, results={})

    def build(self, text):
        commit(self.wt, {self.FILE: text, "app.js": "x = 2\n"}, "build (#1)")
        return nf.broken(self.wt, self.head, self.protected)

    def test_it_records_only_the_test_writers_own_lines(self):
        self.assertEqual(self.protected, {self.FILE: [NEW_TEST.splitlines()]})

    def test_a_failed_diff_throws_and_does_not_turn_the_guard_off(self):
        # #368: an empty result would leave the file unguarded
        real = nf.process.try_run

        def try_run(*cmd, **kw):
            if "-U0" in cmd:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: bad object")
            return real(*cmd, **kw)

        failing = mock.patch.object(nf.process, "try_run", try_run)
        with failing, self.assertRaisesRegex(RuntimeError, "-U0.*bad object"):
            nf.added_lines(self.wt, self.start)

    def test_a_failed_file_list_throws_the_guards_own_error(self):
        with self.assertRaisesRegex(nf.DiffFailed, "no-such-ref"):
            nf.added_lines(self.wt, "no-such-ref")

    def test_a_last_added_lines_trailing_spaces_are_kept(self):
        commit(self.wt, {self.FILE: OLD_TEST + "\n" + NEW_TEST + "// end  \n"}, "test: more")
        self.assertEqual(nf.added_lines(self.wt, self.head), {self.FILE: [["// end  "]]})

    def test_blank_only_added_blocks_guard_nothing(self):
        commit(self.wt, {self.FILE: OLD_TEST + "\n\n" + NEW_TEST + "\n  \n"}, "test: blank")
        self.assertEqual(nf.added_lines(self.wt, self.head), {})

    def test_an_older_test_tightened_in_the_same_file_carries_on_and_is_listed(self):
        tightened = OLD_TEST.replace("500", "200")
        self.assertEqual(self.build(tightened + "\n" + NEW_TEST), "")
        self.assertEqual(
            self.n.files.changed_tests(1, self.wt, self.head, self.protected), [self.FILE]
        )
        self.assertEqual(self.n.tickets.data["1"]["changedTests"], [self.FILE])
        self.assertIn(self.FILE, (self.wt / nf.handoff("changed-tests")).read_text())

    def test_lines_added_around_and_inside_older_tests_carry_on(self):
        text = "import { sum } from '../app'\n" + OLD_TEST + "\n" + NEW_TEST + "// more\n"
        self.assertEqual(self.build(text), "")

    def test_a_test_writer_fix_guards_its_lines_where_it_left_them_and_no_older_line(self):
        # #373: the older test above stays unguarded; the fixed line joins its block
        fixed = NEW_TEST.replace("toBe(3)", "toBe(3) // per criterion 1")
        commit(self.wt, {self.FILE: OLD_TEST + "\n" + fixed}, "test: fix acceptance tests for #1")
        self.assertEqual(
            nf.after_fix(self.wt, self.head, self.protected), {self.FILE: [fixed.splitlines()]}
        )

    def test_a_test_writer_fix_that_drops_one_block_keeps_the_others_guarded(self):
        both = {self.FILE: [OLD_TEST.splitlines(), NEW_TEST.splitlines()]}
        commit(self.wt, {self.FILE: NEW_TEST}, "test: fix acceptance tests for #1")
        self.assertEqual(
            nf.after_fix(self.wt, self.head, both), {self.FILE: [NEW_TEST.splitlines()]}
        )

    def test_a_test_writer_fix_leaves_files_it_did_not_touch_as_they_were(self):
        commit(self.wt, {"test/b.test.js": "it('b')\n"}, "test: fix acceptance tests for #1")
        self.assertEqual(
            nf.after_fix(self.wt, self.head, self.protected),
            {**self.protected, "test/b.test.js": [["it('b')"]]},
        )

    def test_a_changed_test_writer_line_stops(self):
        broken = self.build(OLD_TEST + "\n" + NEW_TEST.replace("toBe(3)", "toBeTruthy()"))
        self.assertIn(self.FILE, broken)
        self.assertIn("changed or removed", broken)

    def test_a_deleted_test_writer_test_stops(self):
        self.assertIn(self.FILE, self.build(OLD_TEST))

    def test_a_deleted_test_file_stops(self):
        git("rm", "-q", self.FILE, cwd=self.wt)
        git("commit", "-qm", "build (#1)", cwd=self.wt)
        self.assertIn(self.FILE, nf.broken(self.wt, self.head, self.protected))

    def test_lines_already_changed_before_an_agent_run_are_not_its_doing(self):
        # e.g. a later ticket tightened an earlier one's test: the night's review fix isn't
        # blamed for it
        changed = self.build(OLD_TEST + "\n" + NEW_TEST.replace("3", "4"))
        self.assertTrue(changed)
        later = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 3\n"}, "review fix 1")
        self.assertEqual(nf.broken(self.wt, later, self.protected), "")

    def test_the_builder_and_fix_agents_are_told_which_lines(self):
        text = nf.protected_md(self.protected)
        self.assertIn(f"## {self.FILE}", text)
        self.assertIn("expect(sum(1, 2)).toBe(3)", text)
        self.assertNotIn("toBeLessThan(500)", text)

    def test_the_pr_body_and_report_name_changed_existing_tests(self):
        body = nf.ticket_body(1, "night/x", "Adds sum.", changed=[self.FILE])
        self.assertIn(f"Changed existing tests: {self.FILE}", body)
        state = night_state(
            {"1": {"title": "a", "status": "merged", "pr": "u", "changedTests": [self.FILE]}},
            snapshot={"tickets": [1]},
        )
        self.assertIn(f"changed existing tests: {self.FILE}", nf.render_report(state))

    def test_blocks_count_only_whole_and_in_order(self):
        self.assertTrue(nf.intact(["a", "b"], [["a"], ["b"]]))
        self.assertFalse(nf.intact(["b", "a"], [["a"], ["b"]]))  # out of order
        self.assertFalse(nf.intact(["a"], [["a", "b"]]))
