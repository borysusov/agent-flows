"""run_step: one agent run for a step, in a real repo, with a fake agent that edits
the repo the way the step's agent would."""

import tempfile
import types
import unittest
from pathlib import Path

from fake_repo import commit, git, identity
from fakes import nf


class SharedChecks(unittest.TestCase):
    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n"}, "base")
        (self.wt / ".night-flow").mkdir()
        self.asked = []

    def run_step(self, edit=None, answer=None, **kw):
        def ask(ticket, prompt, kind, schema=None):
            self.asked.append((prompt, kind, schema))
            if edit:
                edit(ticket.worktree)
            return answer or {"status": "done", "message": "ok"}

        return nf.run_step(ask, nf.test_writer, self.ticket, **kw)

    def test_the_agent_gets_its_skill_the_shared_rules_and_its_answer_schema(self):
        self.run_step(
            lambda wt: commit(wt, {"t.test.js": "it()\n"}, "test"),
            known="- e2e\n",
        )
        ((prompt, kind, schema),) = self.asked
        self.assertEqual(prompt, f"/night-flow:tests 1\n\n{nf.NIGHT_RULES}\n\n- e2e")
        self.assertEqual((kind, schema), ("tests", nf.test_writer.SCHEMA))

    def test_its_handoff_files_are_written_before_its_agent_runs_with_its_task(self):
        step = types.SimpleNamespace(
            STEP=nf.Step(run="review", name="reviewer", stops_as=nf.StopKind.REVIEW),
            brief=lambda ticket: nf.Brief("ticket-review", "Check the diff.", {"diff": "+x = 2\n"}),
            verify=lambda ticket, before, answer: None,
        )
        seen = []

        def ask(ticket, prompt, kind, schema=None):
            seen.append(
                ((ticket.worktree / nf.handoff("diff")).read_text(), prompt.split("\n\n")[:2])
            )
            return {"status": "done", "message": "ok"}

        self.assertIsNone(nf.run_step(ask, step, self.ticket._replace(number=2)).problem)
        self.assertEqual(seen, [("+x = 2\n", ["/night-flow:ticket-review 2", "Check the diff."])])

    def test_a_brief_says_only_what_differs_from_the_skill_on_the_ticket(self):
        prompt = nf.write_brief(nf.Brief("ticket"), self.ticket)
        self.assertEqual(prompt, f"/night-flow:ticket 1\n\n{nf.NIGHT_RULES}")

    def test_a_handoff_given_as_none_is_gone_before_the_agent_runs(self):
        (self.wt / nf.handoff("partial")).write_text("an earlier claim\n")
        brief = nf.Brief("ticket-review", handoffs={"diff": "+x\n", "partial": None})
        nf.write_brief(brief, self.ticket)
        self.assertEqual((self.wt / nf.handoff("diff")).read_text(), "+x\n")
        self.assertFalse((self.wt / nf.handoff("partial")).exists())
        nf.write_brief(brief, self.ticket)  # with none there, nothing to remove

    def test_its_work_passes_the_shared_checks_then_its_verify(self):
        out = self.run_step(lambda wt: commit(wt, {"t.test.js": "it()\n"}, "test"))
        self.assertEqual(out, nf.Outcome({"status": "done", "message": "ok"}, None))
        problem = self.run_step().problem  # its verify: done, but nothing committed
        self.assertEqual(str(problem), "the test writer said done but made no commits")

    def test_changes_left_uncommitted_stop_it(self):
        def edit(wt):
            commit(wt, {"test/b.test.js": "it('b')\n"}, "test: more")
            (wt / "app.js").write_text("x = 9\n")

        problem = self.run_step(edit).problem
        self.assertEqual(problem.kind, "no-change")
        self.assertIn("the test writer left changes it didn't commit", str(problem))
        self.assertIn("app.js", str(problem))

    def test_an_agent_that_stops_is_a_problem_of_its_own_kind(self):
        problem = self.run_step(answer={"status": "blocked", "message": "no spec"}).problem
        self.assertEqual(
            (problem.kind, str(problem)), ("question", "the test writer says blocked: no spec")
        )
        wrong = {"status": nf.TEST_WRONG, "message": "criterion 2 contradicts 3"}
        problem = self.run_step(answer=wrong).problem
        self.assertEqual(problem.kind, "test-wrong")

    def test_changed_acceptance_tests_stop_it_first(self):
        commit(self.wt, {"test/a.test.js": "it('sums')\n"}, "test: acceptance tests")
        tests = nf.added_lines(self.wt, "HEAD~1")
        problem = self.run_step(
            lambda wt: commit(wt, {"test/a.test.js": "it('adds')\n"}, "build"), tests=tests
        ).problem
        self.assertEqual(problem.kind, "tests-changed")
        self.assertEqual(
            str(problem),
            "the test writer changed the acceptance tests: test/a.test.js (lines the test writer "
            "wrote were changed or removed)",
        )


if __name__ == "__main__":
    unittest.main()


class SharedVerifies(unittest.TestCase):
    """The verifies two steps share: a fix's (ci fix, night fix) and a review's (ticket review,
    night review)."""

    STEP = nf.Step(run="x-fix", name="x agent", stops_as=nf.StopKind.CI)

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.ticket = nf.Ticket(1, self.wt, "ticket/1-x", None)
        git("init", "-q", cwd=self.wt)
        commit(self.wt, {"app.js": "x = 1\n", "test/a.test.js": "it()\n"}, "base")
        self.before = nf.head(self.wt)

    def test_a_fix_that_commits_a_change_to_code_passes(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "fix")
        self.assertIsNone(nf.committed_fix(self.ticket, self.before, self.STEP))

    def test_a_fix_that_made_no_commits_stops_as_its_step(self):
        problem = nf.committed_fix(self.ticket, self.before, self.STEP)
        self.assertEqual(
            (problem.kind, str(problem)), ("ci", "the x agent said done but made no commits")
        )

    def test_a_fix_that_changed_an_existing_test_stops_first(self):
        commit(self.wt, {"test/a.test.js": "it.skip()\n"}, "fix")
        problem = nf.committed_fix(self.ticket, self.before, self.STEP)
        self.assertEqual(problem.kind, nf.StopKind.TESTS_CHANGED)

    def test_a_review_that_committed_nothing_passes(self):
        self.assertIsNone(nf.read_only(self.ticket, self.before, self.STEP))

    def test_a_review_that_committed_stops_as_its_step(self):
        commit(self.wt, {"app.js": "x = 2\n"}, "oops")
        problem = nf.read_only(self.ticket, self.before, self.STEP)
        self.assertEqual(
            (problem.kind, str(problem)), ("ci", "the x agent committed; it may only read the code")
        )

    def test_a_git_diff_its_checks_cannot_read_stops_only_the_ticket(self):
        step = types.SimpleNamespace(
            STEP=self.STEP,
            brief=lambda ticket: nf.Brief("ci-fix"),
            verify=lambda ticket, before, answer: nf.committed_fix(ticket, "f" * 40, self.STEP),
        )

        def ask(ticket, prompt, kind, schema=None):
            return {"status": "done", "message": "ok"}

        with self.assertRaises(nf.TicketStop) as stop:
            nf.run_step(ask, step, self.ticket)
        reason = nf.stop_of(stop.exception)
        # its key stays "test-guard", so old nights still read; the words say protected lines
        self.assertEqual(reason.kind, "test-guard")
        self.assertTrue(str(reason).startswith("can't read the protected lines: "), reason)
        gap = nf.GAPS[nf.StopKind.TEST_GUARD]
        self.assertNotIn("test guard", " ".join(gap).lower())
        self.assertIn("protected lines", gap[0])


class StepCards(unittest.TestCase):
    # the test writer answers in fix mode as itself: its two cards share one run and name
    CARDS = tuple(
        s for s in vars(nf.steps).values() if hasattr(s, "STEP") and s is not nf.test_answer
    )

    def test_each_step_has_its_own_run_and_agent_name(self):
        # its run file, night.log lines, board line and stop messages tell it apart (#376)
        runs = sorted(card.STEP.run for card in self.CARDS)
        self.assertEqual(
            runs,
            [
                "build",
                "ci-fix",
                "night-fix",
                "night-review",
                "rebase",
                "review-fix",
                "tests",
                "ticket-review",
            ],
        )
        self.assertEqual(len({card.STEP.name for card in self.CARDS}), len(self.CARDS))
