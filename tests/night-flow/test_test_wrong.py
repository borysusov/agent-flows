"""#373: when the implementer answers test-wrong, the test writer gets one try to fix or defend
its test, and the build runs again; a second test-wrong stops the ticket. Whole tickets in a
real repo, every agent a fake launch."""

import unittest
from unittest import mock

from fake_github import FakeGitHub
from fake_launch import fake_agents
from fake_repo import cloned, commit, git
from fakes import PLUGIN, fix_night, nf, raised, ticket_on

FILE = "test/sum.test.js"
WRONG = "it('sums', () => {\n  expect(sum(1, 2)).toBe(4)\n})\n"
RIGHT = WRONG.replace("toBe(4)", "toBe(3)")
TICKET = "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] `sum(1, 2)` returns 3\n"
COMPLAINT = f"{FILE} 'sums' expects 4; the criterion says 3"


def handed(wt, name):
    """The handoff file `name` in `wt` as an agent sees it, else None."""
    f = wt / nf.handoff(name)
    return f.read_text() if f.exists() else None


class OneTicket(unittest.TestCase):
    """Ticket #1 in a real repo, its agents fake launches: the helpers only."""

    def setUp(self):
        _, _, self.top = cloned(self, {"sum.js": "// sum\n"})
        nf.exclude_worktree_extras()  # as the night's start does
        self.seen = []  # (run, the test-wrong handoff, the test writer's answer handoff)

    def night(self, answers, labels=(), ci=None, **cfg):
        """Ticket #1 on a fake night, with `labels`: each agent run of a kind takes the next of
        its `answers`, given as {kind: [function(wt) -> answer]}; the ticket review finds
        nothing. With `ci`, the CI waits' results in turn, the ticket goes to its PR for real;
        else its to_merged merges at once."""
        left = {k: list(v) for k, v in answers.items()}
        github = FakeGitHub(
            {
                "pr create": "https://pr/1",
                # the red jobs' logs: job 1 runs the protected test, job 2 the linter
                "run view --job 1": f"FAIL {FILE} sums",
                "run view --job 2": "sum.js:1 E501 line too long",
            }
        )
        n = fix_night(state=self.top.parent / "state", results={}, github=github, **cfg)
        n.say.warn = lambda *a, **k: None

        def write_ticket(num, wt, snap):
            (wt / ".night-flow").mkdir()
            (wt / nf.handoff("ticket")).write_text(TICKET)

        def agent(asked):
            wt = asked.worktree
            self.seen.append((asked.kind, handed(wt, "test-wrong"), handed(wt, "test-answer")))
            if asked.kind == "ticket-review" and not left.get(asked.kind):
                return {"status": "done", "message": "# Review", "findings": []}
            return left[asked.kind].pop(0)(wt)

        n.files.write_ticket = write_ticket
        fake_agents(n, agent)
        if ci is None:
            n.flow.merging.run = mock.Mock(return_value="https://pr/1")
        else:
            n.flow.merging.wait = mock.Mock(side_effect=ci)
        ticket_on(n, nf.Candidate(1, "Sum", labels=tuple(labels)))
        return n

    # the agents' moves
    def writes(self, text):
        def run(wt):
            commit(wt, {FILE: text}, "test: acceptance tests for #1")
            return {"status": "done", "message": "sums"}

        return run

    def complains(self, wt):
        return {"status": nf.TEST_WRONG, "message": COMPLAINT}

    def builds(self, wt):
        commit(wt, {"sum.js": "sum = (a, b) => a + b\n"}, "build (#1)")
        return {"status": "done", "message": "adds sum"}

    def defends(self, wt):
        return {"status": nf.test_answer.TEST_RIGHT, "message": "criterion 2 says 4"}


class TestWrongRetry(OneTicket):
    def setUp(self):
        super().setUp()
        self.untracked_after_reset = None  # what the second build finds untracked

    def test_a_fixed_test_is_guarded_anew_and_the_ticket_goes_on(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.writes(RIGHT)],
                "build": [self.complains, self.builds],
            }
        )
        record = n.tickets.data["1"]
        self.assertNotEqual(record.get("status"), "stopped", record)
        self.assertEqual(
            [s[0] for s in self.seen], ["tests", "build", "tests", "build", "ticket-review"]
        )
        # the test writer's second run reads the complaint; the build's second its answer
        self.assertIn(COMPLAINT, self.seen[2][1])
        self.assertIn("sums", self.seen[3][2])
        # the fixed lines are the guarded ones now, not the wrong ones
        self.assertEqual(n.flow.merging.run.call_args.args[2], {FILE: [RIGHT.splitlines()]})
        guarded = handed(n.folder.worktree(1), "protected-tests")
        self.assertIn("toBe(3)", guarded)
        self.assertNotIn("toBe(4)", guarded)

    def test_a_defended_test_stays_guarded_and_the_build_reads_why(self):
        n = self.night(
            {"tests": [self.writes(WRONG), self.defends], "build": [self.complains, self.builds]}
        )
        record = n.tickets.data["1"]
        self.assertNotEqual(record.get("status"), "stopped", record)
        self.assertIn("says its test is right: criterion 2 says 4", self.seen[3][2])
        self.assertEqual(n.flow.merging.run.call_args.args[2], {FILE: [WRONG.splitlines()]})

    def test_a_second_test_wrong_stops_the_ticket_naming_both_and_the_answer(self):
        again = {"status": nf.TEST_WRONG, "message": "still 4 against 3"}
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.defends],
                "build": [self.complains, lambda wt: again],
            }
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "test-wrong"))
        self.assertEqual(
            record["reason"],
            "the implementer says a test is wrong: still 4 against 3, after the test writer's "
            f"answer: the implementer says a test is wrong: {COMPLAINT}; the test writer says "
            "its test is right: criterion 2 says 4",
        )
        self.assertEqual([s[0] for s in self.seen], ["tests", "build", "tests", "build"])

    def test_the_build_may_not_change_the_fixed_lines(self):
        def weakens(wt):
            commit(wt, {FILE: RIGHT.replace("toBe(3)", "toBeTruthy()")}, "build (#1)")
            return {"status": "done", "message": "adds sum"}

        n = self.night(
            {"tests": [self.writes(WRONG), self.writes(RIGHT)], "build": [self.complains, weakens]}
        )
        self.assertEqual(n.tickets.data["1"]["kind"], "tests-changed")

    def test_a_fix_that_commits_code_stops_the_ticket(self):
        def stubs(wt):
            commit(wt, {FILE: RIGHT, "sum.js": "stub\n"}, "test: fix")
            return {"status": "done", "message": "fixed"}

        n = self.night({"tests": [self.writes(WRONG), stubs], "build": [self.complains]})
        record = n.tickets.data["1"]
        self.assertEqual(record["kind"], "tests-changed")
        self.assertEqual(
            record["reason"],
            f"the implementer says a test is wrong: {COMPLAINT}; then the test writer committed "
            "files that aren't tests: sum.js",
        )

    def test_a_defence_that_commits_stops_the_ticket(self):
        def both(wt):
            commit(wt, {FILE: RIGHT}, "test: fix")
            return self.defends(wt)

        n = self.night({"tests": [self.writes(WRONG), both], "build": [self.complains]})
        self.assertIn(
            f"the test writer said its test is right but committed: {FILE}",
            n.tickets.data["1"]["reason"],
        )

    def test_what_the_build_did_before_its_test_wrong_is_undone(self):
        # it should change nothing: its commits and edits would blame the test writer
        def builds_after(wt):  # what the second build finds in its worktree
            self.untracked_after_reset = git(
                "ls-files", "--others", "--exclude-standard", cwd=wt
            ).splitlines()
            return self.builds(wt)

        def half_then_complains(wt):
            commit(wt, {"sum.js": "half\n"}, "half (#1)")
            (wt / FILE).write_text("edited\n")
            (wt / "scratch.js").write_text("left behind\n")  # untracked: it goes too
            return self.complains(wt)

        n = self.night(
            {
                "tests": [self.writes(WRONG), self.writes(RIGHT)],
                "build": [half_then_complains, builds_after],
            }
        )
        record = n.tickets.data["1"]
        self.assertNotEqual(record.get("status"), "stopped", record)
        log = git("log", "--format=%s", cwd=n.folder.worktree(1)).splitlines()
        self.assertNotIn("half (#1)", log)
        self.assertEqual(self.untracked_after_reset, [])

    def test_an_untracked_file_from_before_the_build_stays(self):
        # setup's output, say, that the repo doesn't ignore: only what the build added goes
        def writes_and_leaves(wt):
            answer = self.writes(WRONG)(wt)
            (wt / "setup.out").write_text("from setup\n")  # after its commit: untracked
            return answer

        def builds_after(wt):
            self.untracked_after_reset = git(
                "ls-files", "--others", "--exclude-standard", cwd=wt
            ).splitlines()
            return self.builds(wt)

        def leaves_then_complains(wt):
            (wt / "scratch.js").write_text("left behind\n")
            return self.complains(wt)

        def fixes_its_test_only(wt):  # commits its test file, not setup.out
            (wt / FILE).write_text(RIGHT)
            git("commit", "-qm", "test: fix", FILE, cwd=wt)
            return {"status": "done", "message": "fixed"}

        self.night(
            {
                "tests": [writes_and_leaves, fixes_its_test_only],
                "build": [leaves_then_complains, builds_after],
            }
        )
        self.assertEqual(self.untracked_after_reset, ["setup.out"])

    def test_a_failed_diff_after_the_answer_stops_the_ticket_as_test_guard(self):
        # #368: the guard can't read the fix, so it can't tell which lines to protect
        def fails(*a, **k):
            raise nf.DiffFailed("git diff failed: fatal: bad object")

        with mock.patch.object(nf.ticket_flow, "after_fix", fails):
            n = self.night(
                {
                    "tests": [self.writes(WRONG), self.writes(RIGHT)],
                    "build": [self.complains, self.builds],
                }
            )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "test-guard"))
        self.assertIn("fatal: bad object", record["reason"])

    def test_a_fix_with_no_commit_stops_the_ticket(self):
        def claims(wt):
            return {"status": "done", "message": "fixed"}

        n = self.night({"tests": [self.writes(WRONG), claims], "build": [self.complains]})
        self.assertEqual(n.tickets.data["1"]["kind"], "no-change")

    def test_with_tests_off_a_test_wrong_stops_at_once(self):
        n = self.night({"build": [self.complains]}, labels=[nf.TESTS_OFF])
        self.assertEqual(n.tickets.data["1"]["kind"], "test-wrong")
        self.assertEqual([s[0] for s in self.seen], ["build"])

    def test_a_fix_that_adds_a_test_guards_it_and_keeps_the_others(self):
        other = "it('adds zero', () => {\n  expect(sum(0, 2)).toBe(2)\n})\n"
        fixed = other + "\n" + RIGHT + "\n" + other.replace("0", "5")
        n = self.night(
            {
                "tests": [self.writes(other + "\n" + WRONG), self.writes(fixed)],
                "build": [self.complains, self.builds],
            }
        )
        # one block, as the test writer's first commit was one: its lines, fixed, and the new test
        self.assertEqual(n.flow.merging.run.call_args.args[2], {FILE: [fixed.splitlines()]})


RED = nf.ci_wait.Red([{"name": "e2e", "link": "x/runs/5/job/1"}])


class ReviewTestWrong(OneTicket):
    """#451: the ticket review's test-wrong (a test that contradicts the ticket, is too slow or
    sits at the wrong level) gets the test writer's one answer too, then the review again."""

    SLOW = f"{FILE} 'sums' runs the whole app twice (5 min) in the unit suite"

    def slow(self, wt):
        return {"status": nf.TEST_WRONG, "message": self.SLOW}

    def test_the_test_writer_answers_once_and_the_review_runs_again(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.writes(RIGHT)],
                "build": [self.builds],
                "ticket-review": [self.slow],
            }
        )
        record = n.tickets.data["1"]
        self.assertNotEqual(record.get("status"), "stopped", record)
        self.assertEqual(
            [s[0] for s in self.seen],
            ["tests", "build", "ticket-review", "tests", "ticket-review"],
        )
        self.assertIn(self.SLOW, self.seen[3][1])  # the test writer reads the complaint
        self.assertIn("sums", self.seen[4][2])  # the review its answer
        self.assertEqual(n.flow.merging.run.call_args.args[2], {FILE: [RIGHT.splitlines()]})

    def reviews_seeing_checks(self, test_answer):
        """The check record each ticket review reads, when the build recorded `npm test` and the
        first review sends a test back to the test writer, who answers `test_answer`."""
        seen = []

        def builds(wt):
            check = {"command": "npm test", "exit": 0, "tail": "1 passed"}
            return {**self.builds(wt), "checks": [check]}

        def review(answer):
            def run(wt):
                seen.append(handed(wt, "checks"))
                return answer

            return run

        done = {"status": "done", "message": "# Review", "findings": []}
        self.night(
            {
                "tests": [self.writes(WRONG), test_answer],
                "build": [builds],
                "ticket-review": [review(self.slow(None)), review(done)],
            }
        )
        return seen

    def test_a_fixed_test_leaves_the_review_no_stale_check_record(self):
        # the record says the old test passed: the second look runs the checks itself
        first, second = self.reviews_seeing_checks(self.writes(RIGHT))
        self.assertIn("npm test", first)
        self.assertIsNone(second)

    def test_a_defended_test_keeps_the_check_record(self):
        first, second = self.reviews_seeing_checks(self.defends)
        self.assertEqual(first, second)

    def test_a_review_test_wrong_after_the_build_s_stops_the_ticket_naming_both(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.defends],
                "build": [self.complains, self.builds],
                "ticket-review": [self.slow],
            }
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "test-wrong"))
        self.assertEqual(
            record["reason"],
            f"the ticket review says a test is wrong: {self.SLOW}, after the test writer's "
            f"answer: the implementer says a test is wrong: {COMPLAINT}; the test writer says "
            "its test is right: criterion 2 says 4",
        )

    def test_the_review_s_second_test_wrong_stops_the_ticket(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.defends],
                "build": [self.builds],
                "ticket-review": [self.slow, self.slow],
            }
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "test-wrong"))
        self.assertIn("criterion 2 says 4", record["reason"])
        self.assertEqual(
            [s[0] for s in self.seen],
            ["tests", "build", "ticket-review", "tests", "ticket-review"],
        )

    def test_with_tests_off_a_review_test_wrong_stops_at_once(self):
        n = self.night(
            {"build": [self.builds], "ticket-review": [self.slow]}, labels=[nf.TESTS_OFF]
        )
        self.assertEqual(n.tickets.data["1"]["kind"], "test-wrong")
        self.assertEqual([s[0] for s in self.seen], ["build", "ticket-review"])


class CiTestWrong(OneTicket):
    """#359: CI is red only on the test writer's protected tests, and the CI fix answers
    test-wrong: the same one answer as the implementer's, then the branch goes on to merged."""

    def ci_complains(self, wt):
        (wt / "sum.js").write_text("tried\n")  # undone: a test-wrong changes nothing
        return {"status": nf.TEST_WRONG, "message": COMPLAINT}

    def ci_fixes(self, wt):
        commit(wt, {"sum.js": "sum = (a, b) => b + a\n"}, "fix CI (#1)")
        return {"status": "done", "message": "fixed CI"}

    def ci(self, *results):
        """The CI waits' `results` in turn; each wait keeps the test file on the pushed branch
        in self.at_wait."""
        self.at_wait, left = [], list(results)
        origin = self.top.parent / "origin"

        def wait(ticket, settle=False, own=None, merge=True):
            self.at_wait.append(git("show", f"refs/heads/{ticket.branch}:{FILE}", cwd=origin))
            return left.pop(0)

        return wait

    def test_a_fixed_test_turns_ci_green_and_the_ticket_merges(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.writes(RIGHT)],
                "build": [self.builds],
                "ci-fix": [self.ci_complains],
            },
            ci=self.ci(RED, nf.ci_wait.Merged()),
            maxFixTries=1,
        )
        record = n.tickets.data["1"]
        self.assertEqual(record["status"], "merged", record)
        self.assertEqual(
            [s[0] for s in self.seen], ["tests", "build", "ticket-review", "ci-fix", "tests"]
        )
        self.assertIn(COMPLAINT, self.seen[4][1])  # the test writer reads the CI fix's words
        # CI first ran the wrong test, then the fixed one, with nothing of the CI fix's
        self.assertEqual(self.at_wait, [WRONG.rstrip("\n"), RIGHT.rstrip("\n")])
        self.assertEqual(record["protected"], {FILE: [RIGHT.splitlines()]})  # guarded anew
        self.assertEqual(len(n.github.sent("issue close 1")), 1)

    def test_a_second_test_wrong_stops_the_ticket_naming_both_and_the_answer(self):
        again = {"status": nf.TEST_WRONG, "message": "still 4 against 3"}
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.defends],
                "build": [self.builds],
                "ci-fix": [self.ci_complains, lambda wt: again],
            },
            ci=self.ci(RED, RED),
            maxFixTries=1,
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "test-wrong"))
        self.assertEqual(
            record["reason"],
            "the CI fix agent says a test is wrong: still 4 against 3, after the test writer's "
            f"answer: the CI fix agent says a test is wrong: {COMPLAINT}; the test writer says "
            "its test is right: criterion 2 says 4",
        )
        # the second CI fix read the test writer's answer
        self.assertIn("criterion 2 says 4", self.seen[-1][2])

    def test_other_checks_red_skip_the_test_writer_and_stop(self):
        # lint is red too, and its log names no protected test: the test writer's answer
        # can't turn CI green, so the script doesn't run it
        red = nf.ci_wait.Red(
            [
                {"name": "e2e", "link": "x/actions/runs/5/job/1"},
                {"name": "lint", "link": "x/actions/runs/5/job/2"},
            ]
        )
        n = self.night(
            {
                "tests": [self.writes(WRONG)],
                "build": [self.builds],
                "ci-fix": [self.ci_complains],
            },
            ci=self.ci(red),
            maxFixTries=1,
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["kind"]), ("stopped", "ci"), record)
        self.assertEqual([s[0] for s in self.seen], ["tests", "build", "ticket-review", "ci-fix"])
        self.assertIn("lint is red too", record["reason"])
        self.assertEqual(git("status", "--porcelain", cwd=n.folder.worktree(1)), "")  # undone

    def test_a_fix_that_changes_an_older_test_updates_the_pr_body(self):
        # the PR is open when the CI fix complains: its "Changed existing tests" line follows
        # the test writer's fix, as does the report's record
        older = "test/old.test.js"
        commit(self.top, {older: "it('old')\n"}, "an older test")
        git("push", "-q", "origin", "HEAD:refs/heads/night/2026-12-06", cwd=self.top)

        def fixes_both(wt):
            commit(wt, {FILE: RIGHT, older: "it('old', 1)\n"}, "test: fix acceptance tests")
            return {"status": "done", "message": "fixed"}

        n = self.night(
            {
                "tests": [self.writes(WRONG), fixes_both],
                "build": [self.builds],
                "ci-fix": [self.ci_complains],
            },
            ci=self.ci(RED, nf.ci_wait.Merged()),
            maxFixTries=1,
        )
        record = n.tickets.data["1"]
        self.assertEqual((record["status"], record["changedTests"]), ("merged", [older]))
        first = n.github.sent("pr create")[0]
        self.assertNotIn("Changed existing tests", first[first.index("--body") + 1])
        edit = n.github.sent("pr edit https://pr/1")
        self.assertEqual(len(edit), 1, n.github.calls)
        body = edit[0][edit[0].index("--body") + 1]
        self.assertIn(f"Changed existing tests: {older} (", body)
        self.assertIn("Closes #1", body)

    def test_a_defended_test_leaves_the_pr_body_alone(self):
        n = self.night(
            {
                "tests": [self.writes(WRONG), self.defends],
                "build": [self.builds],
                "ci-fix": [self.ci_complains, self.ci_fixes],
            },
            ci=self.ci(RED, RED, nf.ci_wait.Merged()),
            maxFixTries=1,
        )
        self.assertEqual(n.tickets.data["1"]["status"], "merged", n.tickets.data["1"])
        self.assertEqual(n.github.sent("pr edit"), [])

    def test_a_defended_test_pushes_no_head_again(self):
        # nothing changed after the defence: no push of the same red head, the next wait at once
        pushed = []
        real = nf.TicketBranch.push

        def push(branch, ticket):
            pushed.append(real(branch, ticket))
            return pushed[-1]

        with mock.patch.object(nf.TicketBranch, "push", push):
            n = self.night(
                {
                    "tests": [self.writes(WRONG), self.defends],
                    "build": [self.builds],
                    "ci-fix": [self.ci_complains, self.ci_fixes],
                },
                ci=self.ci(RED, RED, nf.ci_wait.Merged()),
                maxFixTries=1,
            )
        self.assertEqual(n.tickets.data["1"]["status"], "merged", n.tickets.data["1"])
        self.assertEqual(len(pushed), 2, pushed)  # the build's head, then the CI fix's
        self.assertEqual(len(set(pushed)), 2)
        self.assertEqual(len(self.at_wait), 3)  # the defended head still had its wait

    def test_the_night_fix_has_no_test_writer_so_its_test_wrong_stops(self):
        n = fix_night(state=self.top.parent / "state", github=FakeGitHub())
        fake_agents(n, {"status": nf.TEST_WRONG, "message": COMPLAINT})
        (self.top / ".night-flow").mkdir()
        night = nf.Ticket("night", self.top, "night/x", None)
        reason = raised(
            lambda: n.flow.merging.fix_ci(
                night, RED.failed, {FILE: [["x"]]}, nf.TicketFixes(n.of.cfg, nf.FixBudget(1, 2))
            )
        )
        self.assertEqual(reason.kind, "test-wrong")
        self.assertEqual(
            str(reason), f"CI red (e2e); the CI fix agent says a test is wrong: {COMPLAINT}"
        )


class Words(unittest.TestCase):
    """What the agents are told about the one answer to a test-wrong."""

    SKILLS = PLUGIN / "skills"

    def test_the_test_writer_skill_has_a_fix_mode(self):
        text = (self.SKILLS / "tests" / "SKILL.md").read_text()
        mode = text[text.index("## Fix mode") :]
        for words in (nf.handoff("test-wrong"), "`done`", f"`{nf.test_answer.TEST_RIGHT}`"):
            self.assertIn(words, mode)

    def test_the_test_writer_runs_its_new_tests_once_and_fixes_or_blocks_a_bad_one(self):
        # #451: a test that fails for its own reason, or takes minutes, is caught before commit
        text = (self.SKILLS / "tests" / "SKILL.md").read_text()
        self.assertNotIn("Don't run, fix or judge them", text)
        for words in (
            "Run your new fast tests once",
            "fails on a failed assertion, or because the code the ticket asks for doesn't exist",
            "under 30 seconds",
            "`timeout 120 <the test command>`",
            "a test that hits the limit is too slow",
            "fix it and run it again",
            "answer `blocked`, naming the test and why",
        ):
            self.assertIn(words, text)
        self.assertNotIn("an end-to-end test runs once too", text)

    def test_the_test_writer_runs_no_e2e_test_as_the_shared_rules_say(self):
        # #451 review: the run-once rule must not contradict "never run e2e, start no server"
        text = (self.SKILLS / "tests" / "SKILL.md").read_text()
        step = next(x for x in text.splitlines() if x.startswith("3. "))
        for words in (
            "Don't run an end-to-end test",
            f"`{nf.ALLOWED_CHECK}` line",
            "never a reason for `blocked`",
        ):
            self.assertIn(words, step)
        self.assertIn("never run them yourself, and start no server", nf.NIGHT_RULES)
        mode = text[text.index("## Fix mode") :]
        self.assertIn("too slow or at the wrong level", mode)

    def test_the_ticket_review_sends_a_slow_or_misplaced_protected_test_back(self):
        # #451
        text = (self.SKILLS / "ticket-review" / "SKILL.md").read_text()
        line = next(x for x in text.splitlines() if "return `test-wrong`" in x)
        for words in ("too slow", "wrong level", "naming the test and the problem", "once"):
            self.assertIn(words, line)

    def test_the_implementer_reads_the_answer_and_knows_a_second_stops(self):
        text = (self.SKILLS / "ticket" / "SKILL.md").read_text()
        line = next(x for x in text.splitlines() if x.startswith("- `test-wrong`"))
        self.assertIn(nf.handoff("test-answer"), line)
        self.assertIn("A second `test-wrong` stops the ticket", line)

    def test_tests_are_written_at_the_fastest_level_agents_run(self):
        # #359: an e2e test no agent can run is first seen red in CI
        for skill in ("tests", "ticket"):
            text = (self.SKILLS / skill / "SKILL.md").read_text()
            self.assertIn("fastest level", text, skill)
            self.assertIn("end-to-end only when nothing else covers that interface", text, skill)

    def test_the_ci_fix_may_answer_test_wrong_once_on_protected_tests_only(self):
        text = (self.SKILLS / "ci-fix" / "SKILL.md").read_text()
        line = next(x for x in text.splitlines() if "`test-wrong`" in x)
        for words in (nf.handoff("protected-tests"), nf.handoff("test-answer"), "A second"):
            self.assertIn(words, line)

    def test_its_brief_runs_the_test_writer_in_fix_mode_on_the_complaint(self):
        brief = nf.test_answer.brief(None, "the implementer says a test is wrong: x")
        self.assertEqual(
            (brief.skill, brief.handoffs),
            ("tests", {"test-wrong": "the implementer says a test is wrong: x\n"}),
        )
        self.assertIn("fix mode", brief.line.lower())
        enum = nf.test_answer.SCHEMA["properties"]["status"]["enum"]
        self.assertIn(nf.test_answer.TEST_RIGHT, enum)
        self.assertNotIn(nf.TEST_WRONG, enum)


if __name__ == "__main__":
    unittest.main()
