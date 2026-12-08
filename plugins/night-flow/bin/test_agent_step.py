"""run_step: one agent run for a step, in a real repo, with a fake agent that edits
the repo the way the step's agent would."""

import dataclasses
import tempfile
import types
import unittest
from pathlib import Path

from fakes import commit, git, identity, nf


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
        brief = nf.Brief("ticket")
        self.assertEqual(brief, nf.Brief("ticket", line="", handoffs={}, on=None))
        prompt = nf.write_brief(brief, self.ticket)
        self.assertEqual(prompt, f"/night-flow:ticket 1\n\n{nf.NIGHT_RULES}")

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
        self.assertIn("the test writer changed the acceptance tests: test/a.test.js", str(problem))


class StepRecords(unittest.TestCase):
    """Each step says who it is in one frozen record, not in loose strings."""

    STEPS = (
        "build",
        "ci_fix",
        "night_fix",
        "night_review",
        "rebase",
        "review_fix",
        "test_writer",
        "ticket_review",
    )

    def test_every_step_has_one_frozen_step_and_no_loose_strings(self):
        for name in self.STEPS:
            with self.subTest(name):
                step = getattr(nf, name)
                self.assertIsInstance(step.STEP, nf.Step)
                self.assertIsInstance(step.STEP.stops_as, nf.StopKind)
                for loose in ("RUN", "NAME", "KIND", "DONE", "tidy"):
                    self.assertNotIn(loose, vars(step))
                with self.assertRaises(dataclasses.FrozenInstanceError):
                    step.STEP.name = "other"

    def test_a_step_is_done_with_done_and_tidies_nothing_unless_it_says(self):
        step = nf.Step(run="build", name="implementer", stops_as=nf.StopKind.QUESTION)
        self.assertEqual(
            (step.done, step.tidy, step.schema), (("done",), nf.untouched, nf.STATUS_SCHEMA)
        )
        self.assertEqual(nf.test_writer.STEP.done, ("done", nf.test_writer.NO_TESTS))
        self.assertEqual(nf.ticket_review.STEP.tidy, nf.undo_rewrites)


if __name__ == "__main__":
    unittest.main()
