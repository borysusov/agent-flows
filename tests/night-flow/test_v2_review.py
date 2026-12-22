"""The new code's review and fix loop: findings go to a fix agent and the review runs again,
up to the fix budget; the fact list the review judges test changes by; and a workflow change by
any agent, which stops the ticket whatever the review says."""

import json
import unittest

from fake_outside import night_v2, ticket_prs
from fake_repo import write
from fake_team import DONE, FakeTeam, committed
from nf import config

TRIES = config.DEFAULTS["maxFixTries"]

FOUND = "src/t1.js:1 spec: t1 must say why it returns 1"


class Reviews(FakeTeam):
    """The FakeTeam, whose ticket reviews answer `findings` in turn (the last one for every
    review after); it keeps the handoff files each agent found, by its kind and run."""

    def __init__(self, *findings):
        super().__init__()
        self.findings, self.reviews, self.read = list(findings), 0, []

    def __call__(self, asked):
        folder = asked.worktree / ".night-flow"
        self.read.append((asked.kind, {p.name: p.read_text() for p in folder.iterdir()}))
        return super().__call__(asked)

    def job(self, asked):
        if asked.kind != "ticket-review":
            return super().job(asked)
        found = self.findings[min(self.reviews, len(self.findings) - 1)] if self.findings else []
        self.reviews += 1
        return {**DONE, "findings": found}

    def fix(self, asked):
        """A fix commit of its own each run, so a second fix has something to commit."""
        k = len(self.runs("review-fix"))
        committed(asked.worktree, {f"src/fix-{asked.ticket}.js": f"// fix {k}\n"}, "fix: review")
        return DONE

    def runs(self, kind):
        return [files for k, files in self.read if k == kind]


class WhatAReviewLeaves(unittest.TestCase):
    def test_what_its_test_run_wrote_is_undone_and_the_ticket_merges(self):
        class TestRun(Reviews):
            def job(self, asked):
                if asked.kind == "ticket-review":
                    write(asked.worktree, {"src/app.js": "rewritten\n", "coverage/a.txt": "1\n"})
                return super().job(asked)

        night = night_v2(self, team=TestRun([FOUND], []))
        self.assertEqual(night.code, 0, night.report)
        (pr,) = ticket_prs(night.world)
        show = night.world.origin.git("show", f"{pr['merged'][0]}:src/app.js").stdout
        self.assertEqual(show, "export const app = 1\n")

    def test_its_findings_are_in_the_events(self):
        night = night_v2(self, team=Reviews([FOUND], []))
        events = map(json.loads, (night.folder / "events.jsonl").read_text().splitlines())
        found = [e["findings"] for e in events if e["event"] == "reviewed"]
        self.assertEqual(found, [[FOUND], []])


class TheFixLoop(unittest.TestCase):
    def test_findings_get_a_fix_then_a_clean_review_and_the_ticket_merges(self):
        team = Reviews([FOUND], [])
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 0)
        self.assertEqual(
            [k for k, _ in team.read],
            ["tests", "build", "ticket-review", "review-fix", "ticket-review", "night-review"],
        )
        self.assertIn(FOUND, team.runs("review-fix")[0]["review-findings.md"])
        self.assertIn(FOUND, team.runs("ticket-review")[1]["review-findings.md"])
        pr = next(iter(ticket_prs(night.world)))
        files = night.world.origin.git("ls-tree", "-r", "--name-only", pr["merged"][0]).stdout
        self.assertIn("src/fix-1.js", files)
        self.assertIn("- #1 Ticket 1: merged", night.report)

    def test_findings_that_survive_every_fix_try_stop_it_with_the_reviews_words(self):
        team = Reviews([FOUND])
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertEqual(len(team.runs("review-fix")), TRIES)
        self.assertEqual(len(team.runs("ticket-review")), TRIES + 1)
        self.assertEqual(night.world.prs, {})
        words = night.world.issues[1]["comments"][-1]["body"]
        self.assertIn("the ticket review's findings stand after 2 fix tries", words)
        self.assertIn(f"1. {FOUND}", words)
        self.assertIn("- #1 Ticket 1: stopped: the ticket review's findings stand", night.report)

    def test_a_fix_agent_that_is_not_done_stops_it_with_its_words(self):
        team = Reviews([FOUND], [])
        team.fails = {"review-fix": {"status": "blocked", "message": "the cause is in CI"}}
        night = night_v2(self, team=team)
        self.assertEqual(len(team.runs("ticket-review")), 1)
        self.assertIn("- #1 Ticket 1: stopped: the cause is in CI", night.report)

    def test_a_fix_that_leaves_changes_uncommitted_stops_it(self):
        class Untidy(Reviews):
            def fix(self, asked):
                (asked.worktree / "src" / "left.js").write_text("// left\n")
                return DONE

        night = night_v2(self, team=Untidy([FOUND], []))
        self.assertIn("- #1 Ticket 1: stopped: not committed:", night.report)


GAP = "src/t1.js:1 standards: t1 has no doc comment"


class Leaves(Reviews):
    """Reviews, whose review fix agents leave `left` in turn: a list of findings' numbers."""

    def __init__(self, *findings, left):
        super().__init__(*findings)
        self.left = left

    def fix(self, asked):
        left = self.left[len(self.runs("review-fix")) - 1]
        return {**super().fix(asked), "left": [{"finding": n, "why": f"why {n}"} for n in left]}


class FindingsLeftUnfixed(unittest.TestCase):
    def test_a_finding_the_fix_left_on_a_merged_ticket_is_listed_and_is_no_yes(self):
        night = night_v2(self, team=Leaves([FOUND, GAP], [], left=[[2]]))
        self.assertEqual(night.code, 0)
        self.assertIn("- #1 Ticket 1: merged", night.report)
        self.assertIn(f"\n  - Left unfixed: {GAP}: why 2\n", night.report)
        self.assertIn(
            f"\nNo: a finding left unfixed needs your decision (#1): {GAP}.\n", night.report
        )
        self.assertNotIn(f"Left unfixed: {FOUND}", night.report)

    def test_a_finding_a_later_fix_took_care_of_is_not_left(self):
        night = night_v2(self, team=Leaves([FOUND, GAP], [GAP], [], left=[[2], []]))
        self.assertNotIn("Left unfixed", night.report)
        self.assertIn("\nYes: ", night.report)

    def test_a_finding_an_earlier_fix_left_stays_left_when_the_next_fix_is_about_another(self):
        night = night_v2(self, team=Leaves([GAP], [FOUND], [], left=[[1], []]))
        self.assertIn(f"\n  - Left unfixed: {GAP}: why 1\n", night.report)


REASON = "test: raise t1's timeout to 20 s, as t1 starts a server (#1)"
BEFORE = {"test/old.test.js": "it('old', () => {})\n", "jest.config.js": "module.exports = {}\n"}


class ChangesTests(Reviews):
    """Reviews, whose code agent also changes the test agent's test, a test from before the
    night and the test config, in one commit that says why."""

    def build(self, asked):
        answer = super().build(asked)
        timeout = "it('t1', () => {\n  expect(t1()).toBe(1)\n}, 20000)\n"
        changes = {"test/t1.test.js": timeout, "test/old.test.js": "it('old', () => 1)\n"}
        committed(
            asked.worktree, {**changes, "jest.config.js": "module.exports = {bail: 1}\n"}, REASON
        )
        return answer


def section(facts, title):
    return facts.split(f"## {title}\n\n")[1].split("\n## ")[0]


class TheFactList(unittest.TestCase):
    def test_a_raised_timeout_with_a_reason_merges_once_the_review_accepts_it(self):
        team = ChangesTests([])
        night = night_v2(self, team=team, files=BEFORE)
        self.assertEqual(night.code, 0)
        facts = team.runs("ticket-review")[0]["fact-list.md"]
        mine = section(facts, "The test agent's files")
        self.assertIn("`test/t1.test.js`, changed since by:", mine)
        self.assertIn(REASON, mine)
        before = section(facts, "Test files from before this ticket that this branch changed")
        self.assertIn("`test/old.test.js`, changed by:", before)
        self.assertNotIn("t1.test.js", before)
        configs = section(facts, "Check configs this branch changed")
        self.assertIn("`jest.config.js`, changed by:", configs)
        self.assertIn(REASON, configs)
        self.assertIn("- #1 Ticket 1: merged", night.report)

    def test_with_no_later_change_each_list_says_so(self):
        team = Reviews([])
        night_v2(self, team=team, files=BEFORE)
        facts = team.runs("ticket-review")[0]["fact-list.md"]
        self.assertIn(
            "- `test/t1.test.js`: unchanged since", section(facts, "The test agent's files")
        )
        for title in (
            "Test files from before this ticket that this branch changed",
            "Check configs this branch changed",
        ):
            self.assertEqual(section(facts, title).strip(), "- none")

    def test_the_code_and_fix_agents_learn_that_tests_are_under_the_review_gate(self):
        team = Reviews([FOUND], [])
        night_v2(self, team=team)
        for kind in ("build", "review-fix"):
            self.assertIn("review gate", team.runs(kind)[0]["review-gate.md"])
        self.assertNotIn("protected-tests.md", team.runs("build")[0])

    def test_a_fix_agents_change_is_in_the_next_reviews_list(self):
        class FixesTheTest(Reviews):
            def fix(self, asked):
                committed(
                    asked.worktree,
                    {"test/old.test.js": "it('old', () => 2)\n"},
                    "fix: old test checks 2, as the ticket says",
                )
                return DONE

        team = FixesTheTest([FOUND], [])
        night_v2(self, team=team, files=BEFORE)
        first, second = (r["fact-list.md"] for r in team.runs("ticket-review"))
        self.assertNotIn("old.test.js", first)
        self.assertIn("fix: old test checks 2, as the ticket says", second)


CI_FILE = ".github/workflows/ci.yml"


class WorkflowChanges(unittest.TestCase):
    def test_a_code_agent_change_to_a_workflow_stops_it_before_any_review(self):
        team = Reviews([])
        team.code = {1: {"src/t1.js": "export const t1 = () => 1\n", CI_FILE: "on: push\n"}}
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertEqual(team.runs("ticket-review"), [])
        self.assertEqual(night.world.prs, {})
        self.assertIn(f"- #1 Ticket 1: stopped: an agent changed {CI_FILE}", night.report)

    def test_a_fix_agent_change_to_a_workflow_stops_it_whatever_the_review_says(self):
        class FixesCI(Reviews):
            def fix(self, asked):
                committed(asked.worktree, {CI_FILE: "on: push\n"}, "fix: CI")
                return DONE

        team = FixesCI([FOUND], [])
        night = night_v2(self, team=team)
        self.assertEqual(len(team.runs("ticket-review")), 1)
        self.assertIn(f"- #1 Ticket 1: stopped: an agent changed {CI_FILE}", night.report)


if __name__ == "__main__":
    unittest.main()
