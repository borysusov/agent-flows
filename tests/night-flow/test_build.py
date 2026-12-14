"""The build step's verify: given a ticket's worktree, the state before and an answer, the
problem it reports, or none; and its work through run_step."""

import tempfile
import unittest
from pathlib import Path

from fake_repo import NEW_TEST, OLD_TEST, commit, git, identity
from fakes import PLUGIN, nf, night_state

build = nf.build

TEST = "test/app.test.js"


class BuildVerify(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        self.before = git("rev-parse", "HEAD", cwd=self.wt)

    def test_done_with_committed_code_is_no_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "build (#1)")
        self.assertIsNone(build.changes(self.ticket, self.before))

    def test_done_without_a_commit_is_a_no_change_problem(self):
        problem = build.changes(self.ticket, self.before)
        self.assertEqual(problem.kind, "no-change")
        self.assertEqual(str(problem), "the implementer said done but made no commits")

    def test_done_on_the_test_writer_s_commits_alone_is_no_problem(self):
        # #505: a test-only ticket whose new test already passes needs no code
        commit(self.wt, {TEST: NEW_TEST}, "test (#1)")
        self.assertIsNone(build.changes(self.ticket, self.before))

    def test_done_with_no_code_needs_a_passing_check(self):
        # #505: no commit of its own is believed only on its green check record
        def check(code):
            return {"command": "npm test", "exit": code, "tail": ""}

        for checks, problem in (
            ([check(0)], None),
            ([check(0), check(1)], "the implementer said done with no code and no passing check"),
            ([], "the implementer said done with no code and no passing check"),
        ):
            got = build.verify(self.ticket, self.before, {"status": "done", "checks": checks})
            self.assertEqual(got and str(got), problem)

    def test_done_with_its_code_left_uncommitted_is_a_no_change_problem(self):
        (self.wt / "app.js").write_text("x = 2\n")
        problem = build.verify(self.ticket, self.before, {"status": "done", "checks": []})
        self.assertEqual(problem.kind, "no-change")
        self.assertIn("the implementer left changes it didn't commit", str(problem))

    def test_commits_that_change_nothing_are_a_no_change_problem(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "build (#1)")
        commit(self.wt, {"app.js": "x = 1\n"}, "revert it")
        problem = build.changes(self.ticket, self.before)
        self.assertEqual(problem.kind, "no-change")
        self.assertEqual(str(problem), "the implementer said done but its commits change no file")

    def test_its_brief_runs_the_ticket_skill(self):
        self.assertEqual(build.brief(self.ticket), nf.Brief("ticket", "", {}))

    def test_without_a_test_writer_its_brief_says_why(self):
        for why in (build.WITH_TESTS_OFF, build.ALL_BY_HAND):
            handed = build.brief(self.ticket, no_test_writer=why).handoffs
            self.assertEqual(handed, {"no-test-writer": build.NO_TEST_WRITER[why]})
        self.assertNotEqual(
            build.NO_TEST_WRITER[build.WITH_TESTS_OFF], build.NO_TEST_WRITER[build.ALL_BY_HAND]
        )

    def test_existing_tests_that_cover_the_ticket_reach_the_implementer(self):
        # #514: no tests of the test writer's, and the ones that cover each criterion
        covered = [{"criterion": "sum works", "tests": ["test/a.test.js", "test/b.test.js"]}]
        handed = build.brief(self.ticket, no_test_writer=build.COVERED, covered=covered).handoffs
        self.assertIn("Keep them passing and unchanged", handed["no-test-writer"])
        self.assertEqual(
            handed["no-test-writer"],
            build.NO_TEST_WRITER[build.COVERED] + "\n- sum works: test/a.test.js, test/b.test.js",
        )

    def test_without_a_test_writer_it_still_tests_the_logic_it_adds(self):
        # #422: a by-hand ticket ended with no tests for the helper it wrote
        for text in build.NO_TEST_WRITER.values():
            self.assertIn("a unit test for each new helper or piece of logic you write", text)

    def test_seams_the_test_writer_named_reach_the_implementer(self):
        # #445: the tests import a module or export the implementer creates
        seam = {"path": "scripts/frames.mjs", "export": "recorded", "why": "a plain script"}
        text = build.brief(self.ticket, seams=[seam]).handoffs["seams"]
        self.assertIn("`recorded` in `scripts/frames.mjs`: a plain script", text)
        self.assertIn("move the logic there", text)
        self.assertIn("don't duplicate", text)
        self.assertEqual(build.brief(self.ticket, seams=[]), nf.Brief("ticket", "", {}))


class CheckRecordRule(unittest.TestCase):
    def test_the_ticket_skill_asks_for_the_check_record(self):
        # #424: the ticket review reads it instead of running the checks again
        text = PLUGIN.joinpath("skills", "ticket", "SKILL.md").read_text()
        self.assertIn("Give `checks` on every answer", text)
        self.assertIn("`{command, exit, tail}`", text)

    def test_the_record_keeps_only_checks_that_name_a_command(self):
        answer = {"checks": [{"command": "make lint", "exit": 0, "tail": ""}, {"exit": 1}, "x"]}
        self.assertEqual(build.check_record(answer), [answer["checks"][0]])
        self.assertEqual(build.check_record({"checks": "none"}), [])
        self.assertEqual(build.check_record({}), [])


class BuildThroughRunStep(unittest.TestCase):
    """The shared checks, as they name the build step (moved from the old per-step tests)."""

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", TEST: OLD_TEST}, "base")
        start = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {TEST: OLD_TEST + "\n" + NEW_TEST}, "test: acceptance tests for #1")
        self.tests = nf.added_lines(self.wt, start)

    def run_step(self, edit=None, answer=None):
        def ask(ticket, prompt, kind, schema=None):
            wt = ticket.worktree
            self.assertEqual((kind, schema), ("build", build.SCHEMA))
            if edit:
                edit(wt)
            return answer or {"status": "done", "message": "ok"}

        return nf.run_step(ask, build, self.ticket, tests=self.tests)

    def test_a_test_moved_unchanged_passes(self):
        def move(wt):
            (wt / TEST).write_text(OLD_TEST)
            (wt / "test/sum.test.js").write_text("// moved\n" + NEW_TEST)
            (wt / "app.js").write_text("x = 2\n")
            git("add", "-A", cwd=wt)
            git("commit", "-qm", "build (#1)", cwd=wt)

        self.assertIsNone(self.run_step(move).problem)

    def test_a_test_moved_and_changed_stops(self):
        def move(wt):
            (wt / TEST).write_text(OLD_TEST)
            (wt / "test/sum.test.js").write_text(NEW_TEST.replace("toBe(3)", "toBeTruthy()"))
            git("add", "-A", cwd=wt)
            git("commit", "-qm", "build (#1)", cwd=wt)

        problem = self.run_step(move).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertIn(TEST, str(problem))

    def test_a_test_is_wrong_answer_stops_with_its_own_kind(self):
        answer = {
            "status": nf.TEST_WRONG,
            "message": "test/app.test.js 'sums' expects 3; criterion 2 says 4",
        }
        problem = self.run_step(answer=answer).problem
        self.assertEqual(problem.kind, "test-wrong")
        self.assertIn("the implementer says a test is wrong: test/app.test.js 'sums'", str(problem))
        state = night_state(
            {"1": {"title": "a", "status": "stopped", "reason": str(problem), "kind": problem.kind}}
        )
        self.assertIn("An agent said a test is wrong", nf.render_report(state))
        self.assertIn(nf.TEST_WRONG, nf.STATUS_SCHEMA["properties"]["status"]["enum"])

    def test_an_implementer_that_stops_is_a_question(self):
        problem = self.run_step(answer={"status": "blocked", "message": "no spec"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("question", "the implementer says blocked: no spec")
        )

    def test_changes_it_left_uncommitted_are_not_its_problem(self):
        def edit(wt):
            commit(wt, {"app.js": "x = 2\n"}, "build (#1)")
            (wt / "app.js").write_text("x = 3\n")

        self.assertIsNone(self.run_step(edit).problem)


if __name__ == "__main__":
    unittest.main()
