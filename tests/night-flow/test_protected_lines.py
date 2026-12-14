"""The protected lines: the test writer's lines that no later agent may change (#101)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_repo import NEW_TEST, OLD_TEST, commit, git, identity
from fakes import fix_night, nf, night_state


class Trim(unittest.TestCase):
    def test_a_block_loses_its_blank_first_and_last_lines(self):
        self.assertEqual(nf.trim(["", "  a", " ", "b", "  "]), ["  a", " ", "b"])

    def test_an_all_blank_block_is_empty(self):
        self.assertEqual(nf.trim(["", "  "]), [])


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
        real = nf.process.run

        def run(*cmd, **kw):
            if "-U0" in cmd:
                raise nf.process.failed(cmd, "fatal: bad object")
            return real(*cmd, **kw)

        failing = mock.patch.object(nf.process, "run", run)
        with failing, self.assertRaisesRegex(nf.DiffFailed, "git diff failed: fatal: bad object"):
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
        self.assertEqual(self.build(tightened + "\n" + NEW_TEST), [])
        self.assertEqual(
            self.n.files.changed_tests(1, self.wt, self.start, self.protected), [self.FILE]
        )
        self.assertEqual(self.n.tickets.data["1"]["changedTests"], [self.FILE])
        self.assertIn(self.FILE, (self.wt / nf.handoff("changed-tests")).read_text())

    def test_tests_only_appended_to_an_existing_file_are_no_changed_existing_test(self):
        # #452: the test writer's new test below the older one changes no line of it
        commit(self.wt, {"app.js": "x = 2\n"}, "build (#1)")
        self.assertEqual(self.n.files.changed_tests(1, self.wt, self.start, self.protected), [])
        self.assertEqual(self.n.tickets.data["1"]["changedTests"], [])
        self.assertFalse((self.wt / nf.handoff("changed-tests")).exists())

    def test_an_append_to_a_file_with_no_newline_at_its_end_changes_no_line(self):
        # #452: git shows its last line removed and added back
        commit(self.wt, {"test/c.test.js": "it('c')"}, "c, no newline at its end")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"test/c.test.js": "it('c')\nit('d')\n"}, "fix: d")
        self.assertFalse(nf.changes_lines_at(self.wt, before, before, "test/c.test.js"))

    def inserted(self, text, files=None):
        """Whether a commit that makes the file `text` changes the existing lines of the base's
        test file; `files` the base's files, when not the one older test."""
        wt = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=wt)
        commit(wt, files or {self.FILE: OLD_TEST}, "base")
        base = git("rev-parse", "HEAD", cwd=wt)
        commit(wt, {self.FILE: text}, "change")
        return nf.changes_lines_at(wt, base, base, self.FILE)

    def test_an_early_return_inserted_in_an_existing_test_changes_it(self):
        # the owner's rule (#452): an insert inside an existing test is a change
        early = OLD_TEST.replace("{\n", "{\n  return\n", 1)
        self.assertTrue(self.inserted(early))

    def test_a_check_inserted_in_an_existing_test_changes_it(self):
        self.assertTrue(self.inserted(OLD_TEST.replace("})\n", "  expect(x).toBe(1)\n})\n")))

    def test_a_python_line_inserted_between_two_asserts_changes_its_test(self):
        old = "def test_a():\n    assert a\n    assert b\n"
        text = "def test_a():\n    assert a\n    return\n    assert b\n"
        self.assertTrue(self.inserted(text, {self.FILE: old}))

    def test_a_new_test_added_between_existing_ones_changes_none(self):
        both = OLD_TEST + "\n" + "it('b', () => {\n  expect(b).toBe(1)\n})\n"
        middle = OLD_TEST + "\n" + NEW_TEST + "\n" + "it('b', () => {\n  expect(b).toBe(1)\n})\n"
        self.assertFalse(self.inserted(middle, {self.FILE: both}))

    def test_a_new_python_test_function_or_class_in_the_middle_changes_none(self):
        old = "def test_a():\n    assert a\n\n\ndef test_b():\n    assert b\n"
        for new in (
            "def test_new():\n    assert c\n\n\n",
            "@pytest.mark.slow\ndef test_new():\n    assert c\n\n\n",
            "class TestNew:\n    def test_c(self):\n        assert c\n\n\n",
        ):
            with self.subTest(new):
                text = old.replace("def test_b", new + "def test_b")
                self.assertFalse(self.inserted(text, {self.FILE: old}))

    def test_a_skip_marker_added_above_an_existing_test_changes_it(self):
        # a decorator or attribute alone is no new test: it marks the one below
        junit = "@Test\nvoid a() {\n  check();\n}\n\n@Test\nvoid b() {\n  check();\n}\n"
        nunit = "[Test]\nvoid A() {\n  Check();\n}\n\n[Test]\nvoid B() {\n  Check();\n}\n"
        pytest = "def test_a():\n    assert a\n\n\ndef test_b():\n    assert b\n"
        cases = (
            (junit, "@Test\nvoid b", "@Disabled\n"),
            (junit, "@Test\nvoid b", "@Ignore\n"),
            (nunit, "[Test]\nvoid B", '[Ignore("later")]\n'),
            (pytest, "def test_b", "@pytest.mark.skip\n"),
        )
        for old, at, marker in cases:
            with self.subTest(marker):
                text = old.replace(at, marker + at)
                self.assertTrue(self.inserted(text, {self.FILE: old}))

    def test_a_definition_inserted_mid_test_that_swallows_its_asserts_changes_it(self):
        old = "def test_a():\n    assert a\n    assert b\n"
        text = "def test_a():\n    assert a\ndef unused():\n    assert b\n"
        self.assertTrue(self.inserted(text, {self.FILE: old}))

    def test_a_line_inserted_in_a_test_added_after_the_start_changes_no_existing_test(self):
        # #437: NEW_TEST came after `start`; its "})" only reads like the older test's
        tonight = OLD_TEST + "\n" + NEW_TEST
        commit(self.wt, {self.FILE: tonight.replace("toBe(3)\n", "toBe(3)\n  return\n")}, "fix")
        self.assertFalse(nf.changes_lines_at(self.wt, self.start, self.head, self.FILE))

    def test_after_a_rebase_another_tickets_test_change_is_not_this_tickets(self):
        # the night branch moved on with #2's change to an older test; #1 rebased onto it
        other = "test/b.test.js"
        git("checkout", "-q", "-b", "night", self.start, cwd=self.wt)
        commit(self.wt, {other: "it('b')\n"}, "#2 adds b")
        git("checkout", "-q", "-", cwd=self.wt)
        git("rebase", "-q", "night", cwd=self.wt)  # #1 on top, before #2 changes b
        git("checkout", "-q", "night", cwd=self.wt)
        commit(self.wt, {other: "it('b', 2)\n"}, "#2 changes b")
        git("checkout", "-q", "-", cwd=self.wt)
        start = git("rev-parse", "HEAD", cwd=self.wt)  # #1's tests, on the night as it was
        git("rebase", "-q", "night", cwd=self.wt)
        ref = f"refs/remotes/origin/{self.n.files.base}"
        git("update-ref", ref, git("rev-parse", "night", cwd=self.wt), cwd=self.wt)
        tightened = OLD_TEST.replace("500", "200") + "\n" + NEW_TEST
        commit(self.wt, {self.FILE: tightened}, "build (#1)")
        self.assertEqual(self.n.files.changed_tests(1, self.wt, start, self.protected), [self.FILE])

    def test_lines_added_around_and_inside_older_tests_carry_on(self):
        text = "import { sum } from '../app'\n" + OLD_TEST + "\n" + NEW_TEST + "// more\n"
        self.assertEqual(self.build(text), [])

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
        self.assertEqual(broken, [self.FILE])

    def test_a_deleted_test_writer_test_stops(self):
        self.assertEqual(self.build(OLD_TEST), [self.FILE])

    def test_a_deleted_test_file_stops(self):
        git("rm", "-q", self.FILE, cwd=self.wt)
        git("commit", "-qm", "build (#1)", cwd=self.wt)
        self.assertEqual(nf.broken(self.wt, self.head, self.protected), [self.FILE])

    def test_lines_already_changed_before_an_agent_run_are_not_its_doing(self):
        # e.g. a later ticket tightened an earlier one's test: the night's review fix isn't
        # blamed for it
        changed = self.build(OLD_TEST + "\n" + NEW_TEST.replace("3", "4"))
        self.assertTrue(changed)
        later = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 3\n"}, "review fix 1")
        self.assertEqual(nf.broken(self.wt, later, self.protected), [])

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


class TimeoutOnly(unittest.TestCase):
    """#506: a fix may add or raise a protected test's own timeout (vitest/jest's per-test,
    describe or hook timeout, pytest's timeout marker); every other change still stops."""

    FILE = "test/app.test.js"
    TEST = (
        "describe('sum', () => {\n  it('sums', async () => {\n"
        "    expect(sum(1, 2)).toBe(3)\n  }, 5000)\n})\n"
    )

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n"}, "base")
        self.start = git("rev-parse", "HEAD", cwd=self.wt)

    def guard(self, test, fixed, name=None):
        name = name or self.FILE
        commit(self.wt, {name: test}, "test: acceptance tests for #1")
        head = git("rev-parse", "HEAD", cwd=self.wt)
        protected = nf.added_lines(self.wt, self.start)
        commit(self.wt, {name: fixed}, "ci fix (#1)")
        return nf.broken(self.wt, head, protected)

    def test_a_raised_per_test_timeout_carries_on(self):
        self.assertEqual(self.guard(self.TEST, self.TEST.replace("5000", "60_000")), [])

    def test_a_timeout_added_to_a_test_suite_or_hook_carries_on(self):
        plain = self.TEST.replace("}, 5000)", "})")
        hook = "beforeAll(async () => {\n  program = build()\n})\n"
        for test, fixed in (
            (plain, plain.replace("  })", "  }, 10000)")),
            (plain, plain.replace("  })", "  }, { timeout: 10000 })")),
            (plain, plain.replace("it('sums', async", "it('sums', { timeout: 10000 }, async")),
            (plain, plain.replace("describe('sum', ", "describe('sum', { timeout: 10000 }, ")),
            (hook, hook.replace("})", "}, 60000)")),
        ):
            with self.subTest(fixed=fixed):
                self.setUp()
                self.assertEqual(self.guard(test, fixed), [])

    def test_a_pytest_timeout_marker_added_or_raised_carries_on(self):
        test = "@pytest.mark.slow\n@pytest.mark.timeout(5)\ndef test_a():\n    assert a\n"
        for fixed in (
            test.replace("timeout(5)", "timeout(30)"),
            test.replace("@pytest.mark.slow\n", "@pytest.mark.slow\n@pytest.mark.timeout(30)\n"),
            "@pytest.mark.timeout(30)\n" + test,
        ):
            with self.subTest(fixed=fixed):
                self.setUp()
                self.assertEqual(self.guard(test, fixed, "tests/test_a.py"), [])

    def test_a_lowered_or_removed_timeout_stops(self):
        for fixed in (self.TEST.replace("5000", "1000"), self.TEST.replace("}, 5000)", "})")):
            with self.subTest(fixed=fixed):
                self.setUp()
                self.assertEqual(self.guard(self.TEST, fixed), [self.FILE])

    def test_a_lowered_or_removed_pytest_timeout_stops(self):
        test = "@pytest.mark.slow\n@pytest.mark.timeout(30)\ndef test_a():\n    assert a\n"
        for fixed in (
            test.replace("timeout(30)", "timeout(5)"),
            test.replace("@pytest.mark.timeout(30)\n", ""),
            test.replace("slow\n", "slow\n@pytest.mark.timeout(1)\n"),
        ):
            with self.subTest(fixed=fixed):
                self.setUp()
                self.assertEqual(self.guard(test, fixed, "tests/test_a.py"), ["tests/test_a.py"])

    def test_a_raised_timeout_with_a_changed_check_stops(self):
        fixed = self.TEST.replace("5000", "60000").replace("toBe(3)", "toBeTruthy()")
        self.assertEqual(self.guard(self.TEST, fixed), [self.FILE])

    def test_a_body_change_beside_a_raised_timeout_stops(self):
        fixed = self.TEST.replace("5000", "60000").replace(
            "    expect", "    program = shared()\n    expect"
        )
        self.assertEqual(self.guard(self.TEST, fixed), [self.FILE])

    def test_a_raised_delay_inside_the_test_body_stops(self):
        test = "it('waits', async () => {\n  setTimeout(() => {\n    done()\n  }, 100)\n})\n"
        fixed = test.replace("}, 100)", "}, 1000)")
        self.assertEqual(self.guard(test, fixed), [self.FILE])

    def test_a_timeout_on_a_call_that_is_no_test_stops(self):
        test = "it('finds', async () => {\n  await waitFor(found, { timeout: 1000 }, x)\n})\n"
        fixed = test.replace("1000", "9000")
        self.assertEqual(self.guard(test, fixed), [self.FILE])

    def all_stop(self, cases, name=None):
        name = name or self.FILE
        for test, fixed in cases:
            with self.subTest(fixed=fixed):
                self.setUp()
                self.assertEqual(self.guard(test, fixed, name), [name])

    def test_a_test_writer_answer_after_a_raised_timeout_keeps_the_block_guarded(self):
        test = (
            "describe('f', () => {\n  it('a', async () => {\n    expect(f(1)).toBe(2)\n"
            "  }, 5000)\n  it('b', () => {\n    expect(g(1)).toBe(3)\n  })\n})\n"
        )
        raised = test.replace("5000", "60000")
        commit(self.wt, {self.FILE: test}, "test: acceptance tests for #1")
        protected = nf.added_lines(self.wt, self.start)
        commit(self.wt, {self.FILE: raised}, "ci fix (#1)")
        before = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {self.FILE: raised.replace("toBe(3)", "toBe(4)")}, "test: fix #1")
        protected = nf.after_fix(self.wt, before, protected)
        answered = git("rev-parse", "HEAD", cwd=self.wt)
        weak = raised.replace("toBe(3)", "toBe(4)").replace("f(1)).toBe(2)", "true).toBe(true)")
        commit(self.wt, {self.FILE: weak}, "ci fix (#1)")
        self.assertEqual(nf.broken(self.wt, answered, protected), [self.FILE])

    def test_options_anywhere_but_right_after_the_test_name_stop(self):
        body = "it('x', () => load({ timeout: 1 }, url))\n"
        poll = "it('x', () => poll(found, { timeout: 100 }, x))\n"
        table = "test.each([[1, { timeout: 100 }, 2]])('x', (a, b, c) => run(a, b, c))\n"
        name = "it('waits { timeout: 100 }, then', () => run())\n"
        self.all_stop(
            (
                (body, body.replace("1 }", "5 }")),
                ("it('x', () => load(url))\n", body),
                (poll, poll.replace("100", "1000")),
                (table, table.replace("100", "1000")),
                (name, name.replace("100", "1000")),
            )
        )

    def test_a_timeout_that_closes_an_inner_call_stops(self):
        wait = "it('t', () => waitFor(() => {\n  expect(x)\n}, { timeout: 100 }))\n"
        retry = "it('t', () => expect(retry(() => {\n  check()\n}))\n"
        throws = "it('t', () => expect(() => {\n  run()\n}).toThrow('x'))\n"
        var = "describe('d', () => {\n  test = withRetries(() => {\n    check()\n  }, 2)\n})\n"
        quoted = "it('a)', () => retry(() => {\n  check()\n})\n)\n"
        after = "it('a', () => {}); retry(() => {\n  check()\n})\n"
        self.all_stop(
            (
                (wait, wait.replace("100", "1000")),
                (retry, retry.replace("}))", "}, 1000))")),
                (throws, throws.replace("})", "}, 1)")),
                (var, var.replace("}, 2)", "}, 5)")),
                (quoted, quoted.replace("})", "}, 3)")),
                (after, after.replace("\n})", "\n}, 50)")),
            )
        )

    def test_a_timeout_of_zero_means_no_limit_and_stops(self):
        plain = self.TEST.replace("}, 5000)", "})")
        self.all_stop(
            (
                (plain, plain.replace("  })", "  }, 0)")),
                (self.TEST.replace("5000", "0"), self.TEST.replace("5000", "100")),
            )
        )

    def test_a_pytest_marker_inserted_where_it_marks_no_test_stops(self):
        js = "it('a', () => {\n  run()\n  check()\n})\n"
        doc = 'EXPECTED = """\nline one\nline two\n"""\n'
        test = "@pytest.mark.slow\ndef test_a():\n    assert a\n"
        self.all_stop([(js, js.replace("run()\n", "run()\n@pytest.mark.timeout(5)\n"))])
        self.all_stop(
            (
                (doc, doc.replace("one\n", "one\n@pytest.mark.timeout(5)\n")),
                (test, test.replace("slow\n", "slow\n@pytest.mark.timeout(0)\n")),
            ),
            "tests/test_a.py",
        )


if __name__ == "__main__":
    unittest.main()
