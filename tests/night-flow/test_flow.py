"""A ticket's flow: its steps, its PR, its CI wait and merge; and the night's review and fix."""

import json
import os
import re
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub, in_turn
from fake_launch import fake_agents
from fake_repo import NEW_TEST, OLD_TEST, cloned, commit, git, identity
from fakes import (
    PLUGIN,
    bare,
    fix_night,
    gaps_of,
    issue_json,
    logged,
    merge,
    nf,
    night_state,
    queue_night,
    raised,
    stopped_on,
    ticket_on,
)


def build(
    reviews=((),),
    to_merged="https://pr/1",
    dirty="",
    labels=(),
    claude=None,
    files=(),
    state=None,
    empty=(),
    verdict=None,
    red_flags=(),
    **cfg,
):
    """build_ticket(#1) with fake agents and git: each ticket review answers the next of
    `reviews` (its findings), every other agent run is `claude` (else a plain done);
    `dirty` is what `git status` shows once a review ran; `files` (name: text) are in the
    worktree, over a ticket file with one criterion a test can check and ten-line sum.js and
    a.js; `empty` the kinds of agent run that commit nothing (every other commits one test
    file); `state` is the night's folder (else a new one); `verdict` the ticket review's answer
    on a partial claim, if any, and `red_flags` its redFlags. Each review's partial.md, as it
    saw it, goes to n.partial_seen."""
    # its github's calls: every gh call the ticket made
    n = fix_night(state=state or Path(tempfile.mkdtemp()), results={}, github=FakeGitHub(), **cfg)
    n.state = n.folder.path
    logged(n)

    def write_ticket(num, wt, snap):
        (wt / ".night-flow").mkdir(parents=True)
        base = {nf.handoff("ticket"): TESTABLE_TICKET, "sum.js": TEN_LINES, "a.js": TEN_LINES}
        for name, text in {**base, **dict(files)}.items():
            (wt / name).write_text(text)

    n.files.write_ticket = write_ticket
    answers = iter(reviews)
    n.findings_seen = []  # review-findings.md, as each fix agent saw it
    n.partial_seen = []
    n.review_findings_seen = []  # review-findings.md, as each ticket review saw it

    def agent(num, wt, prompt, kind, schema=None):
        n.last_run = kind
        if not kind.endswith("review"):
            f = wt / nf.handoff("review-findings")
            n.findings_seen.append(f.read_text() if f.exists() else None)
            if claude:
                return claude(num, wt, prompt, kind, schema=schema)
            return {"status": "done", "message": "ok"}
        n.reviewed_once = True
        f = wt / nf.handoff("review-findings")
        n.review_findings_seen.append(f.read_text() if f.exists() else None)
        claim = wt / nf.handoff("partial")
        n.partial_seen.append(claim.read_text() if claim.exists() else None)
        out = {"status": "done", "message": "# Review", "findings": list(next(answers))}
        out["redFlags"] = list(red_flags)
        return {**out, "partial": verdict} if verdict else out

    fake_agents(n, answering(agent))
    n.agent_runs.step = mock.Mock(wraps=n.agent_runs.step)
    if isinstance(to_merged, nf.Reason):  # its branch stops before it merges
        n.flow.merging.run = mock.Mock(side_effect=nf.TicketStop(to_merged))
    else:
        n.flow.merging.run = mock.Mock(return_value=to_merged)
    n.git = []
    with (
        mock.patch.object(nf.process, "run", build_git(n, dirty, empty)),
        mock.patch.object(nf.process, "try_run", mock.Mock()),
        mock.patch.object(nf.ticket_flow, "added_lines", lambda wt, since: dict(PROTECTED)),
    ):
        ticket_on(n, nf.Candidate(1, "Sum", labels=tuple(labels)))
    n.steps_run = n.agent_runs.step.call_args_list
    return n


def build_git(n, dirty, empty):
    """build()'s `run`: the test writer committed one test and nothing touched it; `git
    status` shows `dirty` once a review ran; an agent run of a kind in `empty` committed
    nothing. Every git call goes to `n.git`."""

    def fake_run(*c, cwd=None):
        n.git.append(c)
        if c[1] == "diff":
            if "--" in c:
                return ""
            return "+the ticket's change" if "..." in c[2] else "test/a.test.js"
        if c[1] == "status":
            return dirty if getattr(n, "reviewed_once", False) else ""
        if c[1] == "rev-list":
            return "0" if getattr(n, "last_run", None) in empty else "1"
        if c[1] == "ls-tree":  # the files on the branch: those on disk
            return "\0".join(str(p.relative_to(cwd)) for p in Path(cwd).rglob("*") if p.is_file())
        return "abc"

    return fake_run


# the ticket review's message in a PR body, as build()'s fake review writes it
REVIEWED = (
    "<details><summary>Ticket review, first look: no finding it lists stands, or the PR would "
    "not be open</summary>\n\n# Review\n\n</details>\n\n"
)

TEN_LINES = "".join(f"line {i}\n" for i in range(1, 11))  # a file the review's findings point at

TESTABLE_TICKET = "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] `sum(1, 2)` returns 3\n"


def answering(agent):
    """A FakeLaunch answer from `agent(number, worktree, prompt, kind, schema=...)`."""
    return lambda asked: agent(
        asked.ticket, asked.worktree, asked.prompt, asked.kind, schema=asked.schema
    )


def agent_runs(n):
    return [(bare(c.prompt), c.kind) for c in n.agent_runs.launch.calls]


TEST_LINES = "".join(f"t{i}\n" for i in range(1, 11))


PROTECTED = {"test/a.test.js": [["it('sums')"]]}  # the fake test writer's own lines


GREEN = {
    "__typename": "CheckRun",
    "name": "test",
    "status": "COMPLETED",
    "conclusion": "SUCCESS",
}


def fake_git(*cmd, cwd=None):
    """`run` for the review-fix tests: one commit since `before`, any other git command is fine
    (`git worktree add` makes the folder)."""
    if cmd[1:3] == ("worktree", "add"):
        Path(cmd[-2]).mkdir(parents=True, exist_ok=True)
    if "--git-path" in cmd:
        return str(GIT_DIR / cmd[-1])
    if "--name-only" in cmd:  # the files the fix commits changed
        return "api.js"
    return "1" if "rev-list" in cmd else "abc"


GIT_DIR = Path(tempfile.mkdtemp())  # fake_git's .git: its info/exclude


BY_HAND_TICKET = """# #1 Sum

## What to build

Show the sum.

## Acceptance criteria

- [ ] A manual run on the owner's machine shows the sum
- [ ] Checked by hand: the sum appears within a second
"""


SUM = "`sum(1, 2)` returns 3"  # TESTABLE_TICKET's one criterion


class CoveredByExistingTests(unittest.TestCase):
    """#514: a test writer that answers no-tests naming, for each criterion not by hand, the
    committed test files that cover it: the script checks each file is on the branch, and the
    ticket goes on without new tests, its PR body listing them."""

    def build(self, covered, ticket=TESTABLE_TICKET, files=()):
        def agent(num, wt, prompt, kind, **kw):
            if kind == "tests":
                return {"status": "no-tests", "message": "already covered", "coveredBy": covered}
            return {"status": "done", "message": "ok"}

        given = {nf.handoff("ticket"): ticket, "sum.test.js": "it('sums')\n", **dict(files)}
        return build(claude=agent, empty=("tests",), files=given)

    def test_existing_tests_for_each_criterion_build_the_ticket_without_new_ones(self):
        n = self.build([{"criterion": SUM, "tests": ["sum.test.js"]}])
        self.assertEqual(n.tickets.data["1"]["status"], "merged")
        self.assertEqual(n.flow.merging.run.call_args.args[2], {})  # no test writer's lines
        self.assertEqual(
            n.tickets.data["1"]["coveredBy"], [{"criterion": SUM, "tests": ["sum.test.js"]}]
        )
        note = (n.state / "wt" / "1" / nf.handoff("no-test-writer")).read_text()
        self.assertIn("sum.test.js", note)
        self.assertIn("Keep them passing and unchanged", note)
        body = n.flow.merging.run.call_args.args[1].body
        self.assertIn(f"- {SUM}: `sum.test.js`", body)
        self.assertIn("#1 no new tests: committed tests cover each criterion", n.lines)
        notes = [text for key in n.view.notes for text, _ in n.view.notes[key]]
        self.assertIn("no new tests: committed tests cover each criterion", notes)  # on the board
        self.assertIn(
            f"no new tests: committed tests cover each criterion ({SUM}: sum.test.js)",
            nf.render_report(n.state),
        )

    def test_its_criterion_may_lose_its_tags_and_case(self):
        ticket = "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] [unit] Sum Works.\n"
        n = self.build([{"criterion": "sum works", "tests": ["./sum.test.js"]}], ticket)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_a_by_hand_criterion_needs_no_test(self):
        ticket = BY_HAND_TICKET + f"- [ ] {SUM}\n"
        n = self.build([{"criterion": SUM, "tests": ["sum.test.js"]}], ticket)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def stopped(self, covered, ticket=TESTABLE_TICKET):
        n = self.build(covered, ticket)
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.tickets.data["1"]["kind"], "question")
        self.assertNotIn("coveredBy", n.tickets.data["1"])
        return n.tickets.data["1"]["reason"]

    def test_a_named_file_not_on_the_branch_stops_the_ticket(self):
        reason = self.stopped([{"criterion": SUM, "tests": ["sum.test.js", "gone.test.js"]}])
        self.assertEqual(
            reason, "the test writer said no-tests, naming tests not on the branch: gone.test.js"
        )

    def test_a_named_file_that_isnt_a_test_stops_the_ticket(self):
        reason = self.stopped([{"criterion": SUM, "tests": ["sum.test.js", "sum.js"]}])
        self.assertEqual(
            reason, "the test writer said no-tests, naming files that aren't tests: sum.js"
        )

    def test_a_long_list_in_a_stop_names_three_and_counts_the_rest(self):
        ticket = TESTABLE_TICKET + "".join(f"- [ ] criterion {i}\n" for i in range(2, 7))
        reason = self.stopped([], ticket)
        self.assertEqual(
            reason,
            f"the test writer said no-tests, naming no existing test for: {SUM}; criterion 2; "
            "criterion 3; and 3 more",
        )

    def test_a_criterion_with_no_file_stops_the_ticket(self):
        ticket = TESTABLE_TICKET + "- [ ] the sum shows in the header\n"
        reason = self.stopped([{"criterion": SUM, "tests": ["sum.test.js"]}], ticket)
        self.assertEqual(
            reason,
            "the test writer said no-tests, naming no existing test for: the sum shows in the "
            "header",
        )

    def test_no_covered_list_stops_naming_every_criterion(self):
        reason = self.stopped([])
        self.assertEqual(
            reason, f"the test writer said no-tests, naming no existing test for: {SUM}"
        )

    def test_a_path_outside_the_repo_stops_the_ticket(self):
        for path in ("../sum.test.js", "/etc/passwd", "test/../../x.test.js"):
            with self.subTest(path=path):
                reason = self.stopped([{"criterion": SUM, "tests": [path]}])
                self.assertEqual(
                    reason, f"the test writer said no-tests, naming tests outside the repo: {path}"
                )

    def test_a_ticket_with_no_criteria_stops(self):
        reason = self.stopped([], "# #1 Sum\n\nShow the sum.\n")
        self.assertEqual(
            reason, "the test writer said no-tests, but the ticket has no acceptance criteria"
        )

    def test_the_criteria_come_from_the_ticket_file_before_the_test_writer_ran(self):
        # a test writer that rewrites the ticket file proves nothing (#321)
        def agent(num, wt, prompt, kind, **kw):
            if kind == "tests":
                (wt / nf.handoff("ticket")).write_text(BY_HAND_TICKET)
                return {"status": "no-tests", "message": "by hand", "coveredBy": []}
            return {"status": "done", "message": "ok"}

        n = build(claude=agent, empty=("tests",))
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertIn("naming no existing test for", n.tickets.data["1"]["reason"])

    def test_its_answer_may_name_the_tests_for_each_criterion(self):
        covered = nf.test_writer.SCHEMA["properties"]["coveredBy"]
        self.assertEqual(covered["items"]["required"], ["criterion", "tests"])
        self.assertEqual(covered["items"]["properties"]["tests"]["items"], {"type": "string"})


class ClosingComment(unittest.TestCase):
    def test_a_merged_ticket_s_close_comment_is_signed(self):
        n = build()
        (close,) = n.github.sent("issue close")
        self.assertIn("night-flow", close[4])
        self.assertEqual(close[4].splitlines()[-1], nf.ATTRIBUTION)  # signed
        self.assertTrue(close[4].startswith("Merged into night/2026-12-06 by https://pr/1."))


class ReviewBudgetCap(unittest.TestCase):
    def test_the_review_over_budget_is_in_the_report(self):
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = ReviewFix.night(ReviewFix(), FakeGitHub({"issue view": issue}))
        n.agent_runs.launch.answers = [nf.TicketStop("review agent run hit maxBudgetUsd ($5)")]
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.night_review()
        report = nf.render_report(n.state)
        self.assertIn("Review stopped: review agent run hit maxBudgetUsd ($5)", report)

    def test_the_review_fix_over_budget_stops_the_fix(self):
        n = ReviewFix.night(ReviewFix())
        n.agent_runs.launch.answers = [nf.TicketStop("fix agent run hit maxBudgetUsd ($5)")]
        report = ReviewFix.fix(ReviewFix(), n)
        self.assertIn("Review fix stopped: fix agent run hit maxBudgetUsd ($5)", report)

    def test_the_review_fix_keeps_its_stop_s_kind(self):
        n = ReviewFix.night(ReviewFix())
        budget = nf.Reason(nf.StopKind.BUDGET, "fix agent run hit maxBudgetUsd ($5)")
        n.agent_runs.launch.answers = [nf.TicketStop(budget)]
        ReviewFix.fix(ReviewFix(), n)
        fix = json.loads((n.state / "fix.json").read_text())
        self.assertEqual((fix["reason"], fix["kind"]), (budget, "budget"))

    def test_a_usage_limit_in_the_review_fix_stops_the_night_with_its_kind(self):
        n = ReviewFix.night(ReviewFix())
        n.agent_runs.launch.answers = [
            nf.NightStop(nf.Reason(nf.StopKind.USAGE, "usage limit, resets 9:00"))
        ]
        ReviewFix.fix(ReviewFix(), n)
        night = json.loads((n.state / "results.json").read_text())["_night"]
        self.assertEqual(night["stops"], [{"text": "usage limit, resets 9:00", "kind": "usage"}])
        self.assertEqual(json.loads((n.state / "fix.json").read_text())["kind"], "usage")


class ReviewFix(unittest.TestCase):
    FINDINGS = ("api.js:3 PATCH mutates before validating (#3)", "list.js:9 ignores a repeat (#3)")

    def test_a_finding_stays_on_its_own_numbered_line(self):
        n = self.night()
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.review_flow.fix_review(n.wt, ["a.js:3 bug\n2. see also b.js", "c.js:1 bug"])
        md = (n.wt / ".night-flow" / "findings.md").read_text()
        self.assertIn("1. a.js:3 bug 2. see also b.js\n2. c.js:1 bug\n", md)

    def night(self, github=None, **cfg):
        """Night parts of 2026-12-05, whose ticket #3 merged, on `github` (else a FakeGitHub)
        with settings `cfg`; its review worktree n.wt, and a fix agent that fixes finding 1."""
        results = {
            "3": {
                "status": "merged",
                "title": "t3",
                "tests": ["test/api.test.js"],
                "protected": {"test/api.test.js": [["it('sums')"]]},
            }
        }
        state = Path(tempfile.mkdtemp())
        n = fix_night(date="2026-12-05", state=state, results=results, github=github, **cfg)
        n.state = n.folder.path
        n.wt = n.state / "wt" / "review"
        (n.wt / ".night-flow").mkdir(parents=True)
        fake_agents(
            n,
            {
                "status": "done",
                "message": "fixed 1",
                "left": [{"finding": 2, "why": "needs the owner"}],
            },
        )
        n.merge_reason = None

        def to_merged(ticket, draft, tests, fixes, answer=None):
            draft.on_pr("https://pr/9")
            if n.merge_reason:
                raise nf.TicketStop(n.merge_reason)
            return "https://pr/9"

        n.flow.merging.run = mock.Mock(side_effect=to_merged)
        # the night PR (#440): its open and CI wait are NightPr's, tested on their own
        n.night_pr = mock.Mock()
        n.night_pr.open.return_value = "https://pr/50"
        n.flow.review_flow.night_pr = n.night_pr
        return n

    def fix(self, n):
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.review_flow.fix_review(n.wt, list(self.FINDINGS))
        return nf.render_report(n.state)

    def test_ctrl_c_while_the_fix_ships_records_it_as_stopped_by_you(self):
        # stop_of gives None while Ctrl+C stops the night: no crash on its kind
        n = self.night()
        n.stops.ctrl_c = True
        n.flow.merging.run = mock.Mock(side_effect=RuntimeError("git push: terminated"))
        report = self.fix(n)
        fix = n.folder.read_fix()
        self.assertEqual((fix["status"], fix["reason"]), ("stopped", "stopped by you"))
        self.assertIn("Review fix stopped: stopped by you", report)
        self.assertNotIn("review fix stopped", report)  # no gap of night-flow's own

    def test_a_hang_up_while_the_fix_ships_says_the_terminal_closed(self):
        n = self.night()
        n.stops.ctrl_c, n.stops.terminal_stop = True, nf.CLOSED  # #504: as night.log says
        n.flow.merging.run = mock.Mock(side_effect=RuntimeError("git push: terminated"))
        report = self.fix(n)
        fix = n.folder.read_fix()
        self.assertEqual((fix["status"], fix["reason"]), ("stopped", nf.CLOSED))
        self.assertIn("Review fix stopped: the terminal closed", report)  # "stopped" once
        self.assertNotIn("review fix stopped", report)  # no gap of night-flow's own

    def test_fix_agent_gets_numbered_findings_and_ships_into_the_night_branch(self):
        n = self.night()
        report = self.fix(n)
        _, _, prompt, kind, schema, _ = n.agent_runs.launch.calls[-1]
        self.assertEqual(
            (bare(prompt), kind, schema), ("/night-flow:fix 2026-12-05", "night-fix", nf.FIX_SCHEMA)
        )
        findings = (n.wt / ".night-flow" / "findings.md").read_text()
        self.assertIn(f"1. {self.FINDINGS[0]}\n2. {self.FINDINGS[1]}\n", findings)
        args = n.flow.merging.run.call_args.args
        self.assertTrue(args[0].branch.startswith("review-fix/2026-12-05"))
        # its tests from before the night are those at the night's start tag (#321)
        self.assertEqual(args[0].start, "night-start-2026-12-05")
        # the test writers' lines of tonight's tickets stay guarded
        self.assertEqual(args[2], {"test/api.test.js": [["it('sums')"]]})
        self.assertIn("it('sums')", (n.wt / nf.handoff("protected-tests")).read_text())
        self.assertIn("https://pr/9", report)
        self.assertIn(f"1. fixed — {self.FINDINGS[0]}", report)
        self.assertIn(f"2. left (needs the owner) — {self.FINDINGS[1]}", report)

    def test_the_fix_pr_has_a_summary_a_findings_table_evidence_and_danger(self):
        # 108: the body reads like a ticket PR, rendered by the script from the agent's answer
        out = {
            "status": "done",
            "message": "Tests: 212 passed.",
            "fixed": [{"finding": 1, "file": "api.js", "test": "test/api.test.js: rejects | bad"}],
            "left": [{"finding": 2, "why": "needs the owner"}],
            "checks": [{"command": "pnpm check", "result": "212 passed"}],
            "danger": "PATCH now validates first: a client that relied on a partial save breaks.",
        }
        body = nf.fix_body("night/2026-12-05", list(self.FINDINGS), out)
        sections = [x for x in body.splitlines() if x.startswith("## ")]
        self.assertEqual(
            sections,
            [
                "## Summary",
                "## Findings",
                "## Evidence",
                "## Left for the morning",
                "## Merge danger",
            ],
        )
        self.assertIn("1 of 2 review findings fixed, 1 left. Tests: 212 passed.", body)
        self.assertIn(
            f"| 1 | {self.FINDINGS[0]} | fixed | api.js | test/api.test.js: rejects \\| bad |",
            body,
        )
        self.assertIn(f"| 2 | {self.FINDINGS[1]} | left | - | - |", body)
        self.assertIn("- `pnpm check`: 212 passed", body)
        self.assertIn(f"- 2. {self.FINDINGS[1]}: needs the owner", body)
        self.assertIn("a client that relied on a partial save breaks", body)
        self.assertTrue(
            body.endswith("Opened by night-flow: fixes for the review of night/2026-12-05.")
        )

    def test_the_fix_pr_body_is_the_rendered_one(self):
        n = self.night()
        self.fix(n)
        body = n.flow.merging.run.call_args.args[1].body
        self.assertTrue(body.startswith("## Summary\n\n1 of 2 review findings fixed, 1 left."))

    def assert_all_left(self, report, reason):
        self.assertIn(reason, report)
        self.assertIn("1. left", report)
        self.assertIn("2. left", report)
        self.assertNotIn("fixed —", report)

    def test_changed_acceptance_test_is_not_shipped_and_named(self):
        n = self.night()
        with mock.patch.object(nf.agent_step, "broken", lambda *a: ["test/api.test.js"]):
            report = self.fix(n)
        n.flow.merging.run.assert_not_called()
        self.assert_all_left(report, "test/api.test.js")

    def test_a_blocked_agent_or_no_commits_is_not_shipped(self):
        for setup, reason in (
            (
                lambda n: setattr(
                    n.agent_runs.launch, "answers", [{"status": "blocked", "message": "no"}]
                ),
                "blocked",
            ),
        ):
            n = self.night()
            setup(n)
            report = self.fix(n)
            n.flow.merging.run.assert_not_called()
            self.assert_all_left(report, reason)
        n = self.night()
        with (
            mock.patch.object(
                nf.process, "run", lambda *c, cwd=None: "0" if "rev-list" in c else "x"
            ),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.review_flow.fix_review(n.wt, list(self.FINDINGS))
        n.flow.merging.run.assert_not_called()
        self.assert_all_left(nf.render_report(n.state), "said done but made no commits")

    def test_pr_not_merged_leaves_every_finding(self):
        n = self.night()
        n.merge_reason = nf.Reason(nf.StopKind.CI, "CI still red after a fix attempt (test)")
        self.assert_all_left(self.fix(n), "CI still red")

    def test_a_crash_is_reported_not_raised(self):
        n = self.night()
        n.agent_runs.launch.answers = [RuntimeError("claude -p exit 1")]
        self.assert_all_left(self.fix(n), "claude -p exit 1")

    def review(self, findings, setup_code=None, fix_review=True, failing=None, covered=(), **cfg):
        """Run review(); `setup_code` is the exit code of the config's `setup`, if it has one;
        `failing` is the night's already-failing.md, if it has one; `covered` is what the
        review marks covered or fixed."""
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        if setup_code is not None:
            cfg["setup"] = "npm ci"
        n = self.night(FakeGitHub({"issue view": issue}), **cfg)
        if failing is not None:
            (n.state / "already-failing.md").write_text(failing)
        review = {
            "status": "done",
            "message": "# Review",
            "findings": findings,
            "covered": list(covered),
        }
        fixed = {"status": "done", "message": "fixed", "left": []}
        n.happened = []  # the setup command and the agent runs, in order
        n.prompts = []  # each agent's whole prompt

        def agent(num, wt, prompt, *a, **k):
            for name in ("api.js", "list.js"):  # where the review's findings point
                (wt / name).write_text(TEN_LINES)
            n.happened.append(("agent", bare(prompt), wt))
            n.prompts.append(prompt)
            failed = wt / nf.handoff(
                "setup-failed"
            )  # what the agent reads: the worktree goes at the end
            n.setup_failed = failed.read_text() if failed.exists() else None
            return fixed if prompt.startswith("/night-flow:fix") else review

        n.agent_runs.launch.answers = [answering(agent)]
        if fix_review:
            n.flow.review_flow.fix_review = mock.Mock()

        def run_command(cmd, cwd, env=None, limit=None, stopping=None):
            if cmd == "npm ci":
                n.happened.append(("setup", cwd))
                return setup_code, "npm ERR! 404"
            return 0, ""

        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(
                nf.process, "try_run", mock.Mock(return_value=mock.Mock(returncode=0))
            ),
            mock.patch.object(nf.process, "run_command", run_command),
        ):
            n.flow.night_review()
        self.assertEqual(n.agent_runs.launch.calls[0].schema, nf.NIGHT_REVIEW_SCHEMA)
        return n

    def test_a_covered_item_shows_its_proof_in_the_report(self):
        # #260: each item the review marks covered or fixed names the file and line showing it
        proof = {"what": "config.js reads the stricter schema", "proof": "config.js:42"}
        n = self.review([], covered=[proof])
        n.flow.review_flow.fix_review.assert_not_called()
        self.assertIn(
            "- config.js reads the stricter schema: covered, config.js:42",
            nf.render_report(n.state),
        )

    def test_a_covered_item_without_proof_is_an_open_finding(self):
        # #260: the review marked a strict read covered while the file still read strictly
        bare = {"what": "data.js reads the stricter schema", "proof": "handled"}
        n = self.review(list(self.FINDINGS), covered=[bare])
        open_one = (
            "data.js reads the stricter schema: marked covered with no file:line that shows it,"
            " so it is open (#260)"
        )
        n.flow.review_flow.fix_review.assert_called_once_with(
            n.wt, [*self.FINDINGS, open_one], None
        )
        self.assertIn(
            "- data.js reads the stricter schema: open, no file and line shows it",
            nf.render_report(n.state),
        )

    def test_the_night_review_skill_asks_the_proof_line_of_each_covered_item(self):
        text = (PLUGIN / "skills" / "review" / "SKILL.md").read_text()
        self.assertIn(
            "`covered`: each reader you marked covered and each finding you call fixed", text
        )
        self.assertIn("`proof`, the `file:line` you read that shows it handled", text)
        self.assertIn("the script reports the item as an open finding", text)

    def test_a_finding_that_points_at_no_real_line_gets_no_fix(self):
        nowhere = "api.js:99 PATCH mutates before validating (#3)"
        n = self.review([*self.FINDINGS, nowhere])
        n.flow.review_flow.fix_review.assert_called_once_with(n.wt, list(self.FINDINGS), None)

    def test_findings_start_one_fix_agent(self):
        n = self.review(list(self.FINDINGS))
        n.flow.review_flow.fix_review.assert_called_once_with(n.wt, list(self.FINDINGS), None)

    def test_the_review_runs_setup_in_its_worktree_before_the_agent(self):
        n = self.review([], setup_code=0)
        self.assertEqual(
            n.happened, [("setup", n.wt), ("agent", "/night-flow:review 2026-12-05", n.wt)]
        )
        self.assertIsNone(n.setup_failed)
        self.assertEqual((n.state / "review.md").read_text(), "# Review")

    def test_a_failed_setup_reviews_by_reading_and_says_so(self):
        n = self.review([], setup_code=1)
        self.assertEqual([e[0] for e in n.happened], ["setup", "agent"])
        self.assertIn("npm ERR! 404", n.setup_failed)  # the agent knows
        review = (n.state / "review.md").read_text()
        self.assertTrue(review.startswith("The review read the code without running the tests"))
        self.assertIn("npm ERR! 404", review)
        self.assertIn("# Review", review)

    def test_a_failed_setup_stops_the_fix_before_its_agent(self):
        n = self.review(list(self.FINDINGS), setup_code=1, fix_review=False)
        self.assertEqual([e[0] for e in n.happened], ["setup", "agent"])  # the review, no fix agent
        n.flow.merging.run.assert_not_called()
        self.assert_all_left(nf.render_report(n.state), "setup failed")

    def test_review_on_a_fresh_clone_keeps_the_night_folder_out_of_git(self):
        exclude = GIT_DIR / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("# git ls-files --others --exclude-from=.git/info/exclude\n")
        self.review([])
        self.review([])  # a second review adds no second line
        self.assertEqual(exclude.read_text().splitlines().count(".night-flow/"), 1)

    def test_a_stopped_review_still_says_setup_failed(self):
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}), setup="npm ci")
        n.agent_runs.launch.answers = [nf.TicketStop("review agent run hit maxBudgetUsd ($5)")]
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.process, "run_command", lambda *a, **k: (1, "npm ERR! 404")),
        ):
            n.flow.night_review()
        review = (n.state / "review.md").read_text()
        self.assertTrue(review.startswith("The review read the code without running the tests"))
        self.assertIn("Review stopped: review agent run hit maxBudgetUsd", review)

    def test_a_setup_that_runs_over_stops_the_review_cleanly(self):
        # it stops the review, not the night: the night still ends with its report
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}), setup="npm ci")
        closed = []
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.process, "run_command", lambda *a, **k: (None, "")),
            mock.patch.object(nf.worktrees, "close_worktree", lambda wt, root: closed.append(wt)),
        ):
            n.flow.night_review()
        review = (n.state / "review.md").read_text()
        self.assertIn("Review stopped: setup `npm ci` ran over", review)
        # once as open_worktree clears the way, once after the stop: none is left open
        self.assertEqual(closed, [n.wt, n.wt])
        self.assertFalse(n.agent_runs.tmp("night").exists())  # its temp folder went too

    def test_setup_runs_once_for_the_review_and_its_fix(self):
        n = self.review(list(self.FINDINGS), setup_code=0, fix_review=False)
        self.assertEqual([e[0] for e in n.happened], ["setup", "agent", "agent"])
        self.assertEqual(n.happened[2][1], "/night-flow:fix 2026-12-05")

    def test_no_findings_no_fix_agent(self):
        self.review([]).flow.review_flow.fix_review.assert_not_called()

    def test_after_the_fix_merged_the_night_pr_opens_and_its_ci_goes_green(self):
        # #440: one PR, opened once the fix's PR merged into the night branch, so its CI runs once
        with mock.patch.object(nf.agent_step, "broken", lambda *a: []):
            n = self.review(list(self.FINDINGS), fix_review=False)
        self.assertEqual(n.folder.read_fix()["status"], "merged")
        self.assertEqual([c[0] for c in n.night_pr.method_calls], ["open", "to_green"])
        ticket, tests, fixes, no_fix = n.night_pr.to_green.call_args.args
        self.assertEqual((ticket.number, ticket.worktree), ("night", None))
        self.assertEqual((ticket.branch, ticket.pr), ("night/2026-12-05", "https://pr/50"))
        self.assertEqual(tests, {"test/api.test.js": [["it('sums')"]]})
        self.assertEqual((fixes.budget.per, no_fix), (2, None))
        self.assertEqual(n.tickets.night["nightPr"], {"url": "https://pr/50", "green": True})

    def test_a_stopped_fix_still_opens_the_night_pr(self):
        n = self.review(list(self.FINDINGS), setup_code=1, fix_review=False)
        self.assertEqual(n.folder.read_fix()["status"], "stopped")
        n.night_pr.open.assert_called_once_with()
        self.assertIn("npm ERR! 404", str(n.night_pr.to_green.call_args.args[3]))  # no CI fix

    def test_ci_that_stays_red_leaves_the_night_pr_open_with_why(self):
        n = self.night()
        why = nf.Reason(nf.StopKind.CI, "CI still red after 2 fix tries (test): https://pr/50")
        n.night_pr.to_green.side_effect = nf.TicketStop(why)
        n.flow.review_flow.night_ci()
        self.assertEqual(n.tickets.night["nightPr"], {"url": "https://pr/50", "stopped": why})

    def test_a_night_pr_that_fails_to_open_says_why(self):
        n = self.night()
        n.night_pr.open.side_effect = RuntimeError("gh pr create: body is too long")
        n.flow.review_flow.night_ci()
        record = n.tickets.night["nightPr"]
        self.assertIsNone(record["url"])
        self.assertIn("body is too long", str(record["stopped"]))
        self.assertIn("Night PR not opened: ", nf.render_report(n.state))
        self.assertIn("body is too long", nf.render_report(n.state))

    def test_after_ctrl_c_no_night_pr_opens(self):
        n = self.night()
        n.stops.ctrl_c = True
        n.flow.review_flow.night_ci()
        n.night_pr.open.assert_not_called()

    def test_a_missing_night_start_tag_stops_the_review_before_its_agent(self):
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}))
        lines = []
        n.say.log = lambda msg, *a, **k: lines.append((msg, k.get("kind")))

        def no_tag(*cmd, cwd=None):
            if "night-start-2026-12-05^{commit}" in cmd:
                raise RuntimeError("git rev-parse failed: unknown revision")
            return fake_git(*cmd, cwd=cwd)

        with (
            mock.patch.object(nf.process, "run", no_tag),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.night_review()
        self.assertEqual(n.agent_runs.launch.calls, [])
        why = "tag night-start-2026-12-05 is missing: the review has no start to diff from"
        self.assertIn(why, (n.state / "review.md").read_text())
        self.assertIn((f"review stopped: {why}", "review-run"), lines)

    def test_a_review_agent_that_stops_is_logged_as_a_gap_of_its_kind(self):
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}))
        lines = []
        n.say.log = lambda msg, *a, **k: lines.append((msg, k.get("kind")))
        n.agent_runs.launch.answers = [{"status": "blocked", "message": "no diff"}]
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.night_review()
        why = "the night review says blocked: no diff"
        self.assertEqual((n.state / "review.md").read_text(), f"Review stopped: {why}")
        self.assertIn((f"review stopped: {why}", "review-run"), lines)

    def test_ctrl_c_during_the_review_records_it_as_stopped_by_you(self):
        # the agent's stop is Ctrl+C's echo, not the review's own stop
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}))
        n.stops.ctrl_c = True
        n.agent_runs.launch.answers = [nf.TicketStop("review agent run was stopped")]
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.night_review()
        self.assertEqual((n.state / "review.md").read_text(), "Review stopped: stopped by you")
        self.assertNotIn("(review.md)", nf.render_report(n.state))  # no gap of night-flow's

    def test_a_hang_up_during_the_review_says_the_terminal_closed(self):
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n = self.night(FakeGitHub({"issue view": issue}))
        n.stops.ctrl_c, n.stops.terminal_stop = True, nf.CLOSED  # #504: as night.log says
        n.agent_runs.launch.answers = [nf.TicketStop("review agent run was stopped")]
        with (
            mock.patch.object(nf.process, "run", fake_git),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.flow.night_review()
        # "stopped" once, and still the terminal's stop, no gap
        self.assertEqual((n.state / "review.md").read_text(), "Review stopped: the terminal closed")
        self.assertNotIn("(review.md)", nf.render_report(n.state))  # no gap of night-flow's

    def test_nothing_protected_is_nothing_broken(self):
        with mock.patch.object(nf.process, "try_run", mock.Mock()) as try_run:
            self.assertEqual(nf.broken(Path("."), "abc", {}), [])
        try_run.assert_not_called()


class TestWriterExtends(unittest.TestCase):
    """#253: a fake night in a real repo where the test writer extends an existing test
    instead of adding a near-copy. The ticket goes on, its PR lists the test under "Changed
    existing tests" (a line inserted inside a test changes it; only a new test added after or
    between the old ones doesn't, #452), and the guard protects only the lines the test writer
    wrote."""

    FILE = "test/app.test.js"
    EXTRA = "  expect(size(big)).toBeLessThan(500)\n"

    def setUp(self):
        _, _, self.top = cloned(self, {"app.js": "x = 1\n", self.FILE: OLD_TEST})
        nf.exclude_worktree_extras()  # as the night's start does

    def night(self, claude):
        n = fix_night(state=self.top.parent / "state", results={}, github=FakeGitHub())
        n.say.warn = lambda *a, **k: None

        def write_ticket(num, wt, snap):
            (wt / ".night-flow").mkdir()
            (wt / nf.handoff("ticket")).write_text(TESTABLE_TICKET)

        n.files.write_ticket = write_ticket
        fake_agents(n, answering(claude))
        n.flow.merging.run = mock.Mock(return_value="https://pr/1")
        ticket_on(n, nf.Candidate(1, "Size cap"))
        return n

    def extend(self, num, wt, prompt, kind, **kw):
        if kind == "tests":  # the new check goes inside the existing test that covers the area
            commit(wt, {self.FILE: OLD_TEST.replace("})\n", self.EXTRA + "})\n")}, "test: #1")
        elif kind == "build":
            commit(wt, {"app.js": "x = 2\n"}, "build (#1)")
        return {"status": "done", "message": "ok", "findings": []}

    def test_a_test_writer_that_commits_code_stops_the_ticket(self):
        # #321: its stub would become guarded and stop the build
        def stub(num, wt, prompt, kind, **kw):
            commit(wt, {self.FILE: OLD_TEST + "it('sums')\n", "sum.js": "stub\n"}, "test: #1")
            return {"status": "done", "message": "ok"}

        n = self.night(stub)
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.tickets.data["1"]["kind"], "tests-changed")
        self.assertEqual(
            n.tickets.data["1"]["reason"],
            "the test writer committed files that aren't tests: sum.js",
        )
        self.assertEqual([c.kind for c in n.agent_runs.launch.calls], ["tests"])

    def test_a_changed_line_of_an_existing_test_is_listed_and_the_ticket_goes_on(self):
        def tighten(num, wt, prompt, kind, **kw):
            if kind == "tests":
                commit(wt, {self.FILE: OLD_TEST.replace("500", "200")}, "test: #1")
                return {"status": "done", "message": "ok", "findings": []}
            answer = self.extend(num, wt, prompt, kind, **kw)
            if kind == "ticket-review":  # the changed line is a red flag it explains
                answer["redFlags"] = [{"flag": 1, "why": "the ticket lowers the cap"}]
            return answer

        n = self.night(tighten)
        self.assertNotEqual(n.tickets.data["1"].get("status"), "stopped", n.tickets.data["1"])
        body = n.flow.merging.run.call_args.args[1].body
        self.assertIn(f"Changed existing tests: {self.FILE}", body)
        self.assertEqual(n.tickets.data["1"]["changedTests"], [self.FILE])

    def test_an_extended_existing_test_is_listed_and_the_ticket_goes_on(self):
        n = self.night(self.extend)
        self.assertNotEqual(n.tickets.data["1"].get("status"), "stopped", n.tickets.data["1"])
        body = n.flow.merging.run.call_args.args[1].body
        self.assertIn(f"Changed existing tests: {self.FILE}", body)
        self.assertIn(self.FILE, n.tickets.data["1"]["changedTests"])
        # only the test writer's own line is guarded, not the older test around it
        self.assertEqual(
            n.flow.merging.run.call_args.args[2], {self.FILE: [[self.EXTRA.rstrip("\n")]]}
        )

    def test_a_failed_guard_diff_stops_only_its_ticket(self):
        # #368: #1's guard can't read its test writer's diff; #2 still goes on to merge
        def writes_tests(num, wt, prompt, kind, **kw):
            if kind == "tests":
                commit(wt, {f"test/t{num}.test.js": NEW_TEST}, f"test: #{num}")
            elif kind == "build":
                commit(wt, {"app.js": f"x = {num + 1}\n"}, f"build (#{num})")
            return {"status": "done", "message": "ok", "findings": []}

        real = nf.process.run

        def run(*cmd, **kw):
            if "-U0" in cmd and "test/t1.test.js" in cmd:
                raise nf.process.failed(cmd, "fatal: bad object")
            return real(*cmd, **kw)

        with mock.patch.object(nf.process, "run", run):
            n = self.night(writes_tests)
            ticket_on(n, nf.Candidate(2, "Two"))
        one = n.tickets.data["1"]
        self.assertEqual((one["status"], one["kind"]), ("stopped", "test-guard"))
        self.assertIn("git diff failed", one["reason"])  # #449: no file path, no value
        self.assertIn("fatal: bad object", one["reason"])
        self.assertEqual(n.stops.reasons, [])  # the night goes on
        self.assertEqual(n.tickets.data["2"]["status"], "merged")
        self.assertEqual(n.flow.merging.run.call_count, 1)

    def test_the_test_writer_skill_says_to_extend_an_existing_test(self):
        text = (PLUGIN / "skills" / "tests" / "SKILL.md").read_text()
        self.assertIn("extend that test", text)
        self.assertIn("Changed existing tests", text)
        self.assertNotIn("change, skip or delete an existing test", text)


class CiTries(unittest.TestCase):
    def setUp(self):
        self.tried = mock.Mock()  # every try_run: git commands that may fail

    def to_merged(self, results, known="", **cfg):
        # its wt/ in a new folder: "." below is not in it, so nothing goes; `known`: what
        # already-failing.md records as failing on the default branch before the night
        github = FakeGitHub({"pr create": "https://pr/1"})
        n = fix_night(state=Path(tempfile.mkdtemp()), github=github, **cfg)
        n.folder.write_failing(*known if known else ("", []))
        n.flow.merging.rebase = mock.Mock(return_value=None)
        n.flow.merging.wait = mock.Mock(side_effect=results)
        n.flow.merging.fix_ci = mock.Mock(return_value=(None, {"t.js": [["x"]]}))

        def run(*c, cwd=None):
            return "https://pr/1"

        with (
            mock.patch.object(nf.process, "run", run),
            mock.patch.object(nf.process, "try_run", self.tried),
        ):
            _, reason = merge(n, nf.Ticket(1, Path("."), "ticket/1-x", None), {"t.js": [["x"]]})
        return n, reason

    RED = nf.ci_wait.Red([{"name": "test", "link": "x/runs/5/job/1"}])

    def test_red_ci_gets_max_fix_tries_then_stops(self):
        n, reason = self.to_merged([self.RED] * 3, maxFixTries=2)
        self.assertEqual(n.flow.merging.fix_ci.call_count, 2)
        self.assertIn("2 fix tries", reason)

    def test_each_head_it_pushes_is_recorded(self):
        # #479: a second try or the next night knows the heads night-flow pushed
        push = mock.Mock(side_effect=["s1", "s2"])
        with mock.patch.object(nf.TicketBranch, "push", push):
            n, _ = self.to_merged([self.RED, nf.ci_wait.Merged()], maxFixTries=2)
        pushed = ["s1", "s2"][: push.call_count]
        self.assertEqual(n.tickets.get(1)["pushed"], pushed)
        self.assertTrue(pushed)

    def test_a_later_try_can_turn_ci_green(self):
        n, reason = self.to_merged([self.RED, self.RED, nf.ci_wait.Merged()], maxFixTries=2)
        self.assertIsNone(reason)
        self.assertEqual(n.flow.merging.fix_ci.call_count, 2)

    KNOWN = ("Checks failing on main before tonight:\n- test: failure\n", ["test"])

    def test_a_check_already_failing_on_the_default_branch_starts_no_fix_and_stops(self):
        # #322: red before the night, it is not the ticket's; a fix can't turn it green
        n, reason = self.to_merged([self.RED] * 3, known=self.KNOWN, maxFixTries=2)
        n.flow.merging.fix_ci.assert_not_called()
        self.assertEqual(reason.kind, "ci")
        self.assertEqual(
            str(reason),
            "test was already failing on main before the night, so it is not this ticket's; "
            "no fix agent runs for https://pr/1",
        )
        self.assertNotIn(("api",), [c[:1] for c in n.github.calls])  # nothing more to read

    def test_a_check_not_failing_before_the_night_gets_its_fix(self):
        known = (self.KNOWN[0].replace("- test:", "- lint:"), ["lint"])
        n, reason = self.to_merged([self.RED, nf.ci_wait.Merged()], known=known)
        self.assertIsNone(reason)
        self.assertEqual(n.flow.merging.fix_ci.call_count, 1)

    def test_nothing_failing_before_the_night_gets_its_fix(self):
        n, reason = self.to_merged([self.RED, nf.ci_wait.Merged()])
        self.assertIsNone(reason)
        self.assertEqual(n.flow.merging.fix_ci.call_count, 1)

    def test_a_merged_branch_is_deleted_on_github_so_its_ticket_can_run_again(self):
        # #385: a ticket/<n>-* branch left on GitHub keeps a partial or reopened ticket from
        # ever being a candidate again
        _, reason = self.to_merged([nf.ci_wait.Merged()])
        self.assertIsNone(reason)
        delete = mock.call("git", "push", "--no-verify", "origin", "--delete", "ticket/1-x")
        self.assertIn(delete, self.tried.mock_calls)

    def test_a_branch_still_red_stays_on_github(self):
        self.to_merged([self.RED] * 3, maxFixTries=2)
        self.assertNotIn("--delete", [a for c in self.tried.mock_calls for a in c.args])

    def test_max_fix_tries_must_be_a_whole_number(self):
        for bad in (-1, "2", 1.5, None, True):
            self.assertIsNotNone(nf.config_error({**nf.DEFAULTS, "maxFixTries": bad}), bad)
        self.assertIsNone(nf.config_error({**nf.DEFAULTS, "maxFixTries": 0}))


class TestWriterSwitch(unittest.TestCase):
    def build(self, to_merged="https://pr/1", labels=(), claude=None, **cfg):
        return build(to_merged=to_merged, labels=labels, claude=claude, **cfg)

    def test_default_runs_the_test_writer_then_the_code_writer(self):
        n = self.build()
        self.assertEqual(
            agent_runs(n),
            [
                ("/night-flow:tests 1", "tests"),
                ("/night-flow:ticket 1", "build"),
                ("/night-flow:ticket-review 1", "ticket-review"),
            ],
        )
        self.assertEqual(n.flow.merging.run.call_args.args[2], PROTECTED)
        self.assertFalse((n.state / "wt" / "1" / ".night-flow" / "no-test-writer.md").exists())
        # no pr.md: the body carries the implementer's done summary
        self.assertEqual(
            n.flow.merging.run.call_args.args[1].body,
            f"Closes #1\n\nok\n\n{REVIEWED}Opened by night-flow for night/2026-12-06.",
        )

    def test_the_test_writers_seams_reach_the_implementer(self):
        # #445: a criterion with no importable seam yet: the implementer creates the one named
        seam = {"path": "scripts/frames.mjs", "export": "recorded", "why": "a plain script"}
        seen = []

        def agent(num, wt, prompt, kind, **kw):
            if kind == "build":
                seen.append((wt / nf.handoff("seams")).read_text())
            seams = {"seams": [seam]} if kind == "tests" else {}
            return {"status": "done", "message": "ok", **seams}

        self.build(claude=agent)
        self.assertEqual(len(seen), 1)
        self.assertIn("`recorded` in `scripts/frames.mjs`", seen[0])

    def test_the_body_is_the_implementers_pr_md(self):
        def implementer(num, wt, prompt, kind, **kw):
            if kind == "build":
                (wt / ".night-flow" / "pr.md").write_text("## Summary\n\nAdds sum.\n")
            return {"status": "done", "message": "ok"}

        n = self.build(claude=implementer)
        self.assertEqual(
            n.flow.merging.run.call_args.args[1].body,
            "Closes #1\n\n## Summary\n\nAdds sum.\n\n"
            f"{REVIEWED}Opened by night-flow for night/2026-12-06.",
        )

    def test_a_ticket_review_fix_s_updated_pr_md_is_the_published_body(self):
        # #250: the fix agent rewrites the body handoff when its fix changes what it says
        def agent(num, wt, prompt, kind, **kw):
            pr = wt / nf.handoff("pr")
            if kind == "build":
                pr.write_text("## Summary\n\nAdds sum, off by one.\n")
            elif kind == "review-fix" and nf.handoff("pr") in prompt:
                pr.write_text("## Summary\n\nAdds sum.\n")
            return {"status": "done", "message": "ok"}

        n = build(reviews=(["sum.js:3 (spec): off by one"], []), claude=agent)
        self.assertEqual(
            n.flow.merging.run.call_args.args[1].body,
            "Closes #1\n\n## Summary\n\nAdds sum.\n\n"
            f"{REVIEWED}Opened by night-flow for night/2026-12-06.",
        )

    def test_the_test_writer_always_runs_and_the_night_records_no_switch(self):
        # #204: no `testWriter` setting; only the tests-off label skips it, per ticket
        self.assertNotIn("testWriter", nf.DEFAULTS)
        n = queue_night([])
        n.flow.run()
        results = json.loads((n.folder.results).read_text())
        self.assertNotIn("testWriter", results["_night"])
        self.assertNotIn("Test writer:", nf.render_report(n.folder.path))


LINT = {"role": "build", "title": "Add a lint step", "why": "none yet"}  # an open follow-up


class ResolvedFollowUps(unittest.TestCase):
    """#320: a follow-up a ticket's run says it resolved stays open until that ticket's PR
    merged."""

    def run_ticket(self, outcome):
        state = Path(tempfile.mkdtemp())
        nf.NightFolder(state).add_follow_ups([{**LINT, "ticket": 2}])

        def agent(num, wt, prompt, kind, **kw):
            out = {"status": "done", "message": "ok"}
            return {**out, "resolved": ["add a lint step"]} if kind == "build" else out

        return build(claude=agent, to_merged=outcome, state=state)

    def open_titles(self, n):
        return [f["title"] for f in nf.merged_follow_ups(n.folder.read_follow_ups())]

    def test_one_its_merged_ticket_resolved_is_no_longer_open(self):
        self.assertEqual(self.open_titles(self.run_ticket("https://pr/1")), [])

    def test_one_the_merged_night_fix_resolved_is_no_longer_open(self):
        n = ReviewFix().night()
        pending = {"ticket": "night", "role": "night-fix", "pending": "Add a lint step"}
        n.folder.add_follow_ups([{**LINT, "ticket": 3}, pending])
        ReviewFix().fix(n)
        self.assertEqual(self.open_titles(n), [])

    def test_one_a_ticket_merged_while_the_night_was_cut_off_resolved_is_no_longer_open(self):
        github = mock.Mock()
        github.json.return_value = {"state": "MERGED"}
        n = fix_night(state=Path(tempfile.mkdtemp()), results={}, github=github)
        pending = {"ticket": 1, "role": "build", "pending": "Add a lint step"}
        n.folder.add_follow_ups([{**LINT, "ticket": 2}, pending])
        n.tickets.start(1, title="a", branch="ticket/1")
        n.tickets.note(1, pr="https://pr/1")
        with mock.patch.object(nf.process, "try_run"):  # no git on the real repo
            n.cleanup.retry_cut_off()
        self.assertEqual(self.open_titles(n), [])

    def test_one_an_undone_cut_off_run_resolved_stays_open_after_a_later_merge(self):
        # the run that said it resolved it is undone: its claim goes with it
        github = mock.Mock()
        github.json.return_value = {"state": "OPEN"}
        n = fix_night(state=Path(tempfile.mkdtemp()), results={}, github=github)
        pending = {"ticket": 1, "role": "build", "pending": "Add a lint step"}
        n.folder.add_follow_ups([{**LINT, "ticket": 2}, pending])
        n.tickets.start(1, title="a", branch="ticket/1")
        n.tickets.note(1, pr="https://pr/1")
        with mock.patch.object(nf.process, "try_run"):
            n.cleanup.retry_cut_off()
        n.folder.resolve_follow_ups(1)  # its re-run merges, resolving nothing
        self.assertEqual(self.open_titles(n), ["Add a lint step"])

    def test_one_a_stopped_ticket_resolved_stays_open(self):
        n = self.run_ticket(nf.Reason(nf.StopKind.CI, "CI still red"))
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(self.open_titles(n), ["Add a lint step"])


class CheckRecord(unittest.TestCase):
    """#424: the implementer's record of the checks it ran is kept with the ticket and handed
    to the ticket review, which then needn't run them again."""

    CHECKS = ({"command": "npm run lint", "exit": 0, "tail": "0 problems"},)

    def run_ticket(self, checks):
        def agent(num, wt, prompt, kind, **kw):
            out = {"status": "done", "message": "ok"}
            return {**out, "checks": checks} if kind == "build" else out

        return build(claude=agent)

    def test_the_record_is_kept_and_reaches_the_ticket_review(self):
        n = self.run_ticket(list(self.CHECKS))
        self.assertEqual(n.tickets.data["1"]["checks"], list(self.CHECKS))
        seen = (n.folder.worktree(1) / nf.handoff("checks")).read_text()
        self.assertIn("## `npm run lint`: exit 0", seen)
        self.assertIn("0 problems", seen)

    def test_a_long_output_keeps_only_its_tail(self):
        n = self.run_ticket([{"command": "pytest", "exit": 1, "tail": "x" * 5000 + "END"}])
        seen = (n.folder.worktree(1) / nf.handoff("checks")).read_text()
        self.assertIn("END", seen)
        self.assertLess(len(seen), 1000)

    def test_no_record_no_handoff(self):
        n = self.run_ticket([])
        self.assertFalse((n.folder.worktree(1) / nf.handoff("checks")).exists())

    def test_the_build_s_schema_asks_for_the_record(self):
        schema = nf.build.SCHEMA
        self.assertIn("checks", schema["required"])
        item = schema["properties"]["checks"]["items"]
        self.assertEqual(item["required"], ["command", "exit", "tail"])
        self.assertEqual(item["properties"]["exit"], {"type": "integer"})


class NightPrFacts(unittest.TestCase):
    """#440: what the night PR's description reads, kept with each ticket as it runs."""

    def built(self, answer, **kw):
        def agent(num, wt, prompt, kind, **k):
            return {"status": "done", **answer} if kind == "build" else {"status": "done"}

        return build(claude=agent, **kw)

    def test_the_code_agent_s_summary_and_decisions_are_kept(self):
        decided = ["Rounds halves up: the ticket names no rounding"]
        n = self.built({"message": "Adds sum() to the API.", "decisions": decided})
        record = n.tickets.data["1"]
        self.assertEqual(record["summary"], "Adds sum() to the API.")
        self.assertEqual(record["decisions"], decided)

    def test_the_code_agent_is_asked_for_decisions_it_may_leave_out(self):
        self.assertNotIn("decisions", nf.build.SCHEMA["required"])
        self.assertEqual(
            nf.build.SCHEMA["properties"]["decisions"],
            {"type": "array", "items": {"type": "string"}},
        )
        text = (PLUGIN / "skills" / "ticket" / "SKILL.md").read_text()
        self.assertIn("`decisions`", text)

    def test_no_decisions_keeps_none(self):
        n = self.built({"message": "Adds sum."})
        self.assertNotIn("decisions", n.tickets.data["1"])

    def test_red_flags_the_review_accepted_are_kept_with_their_reasons(self):
        flag = "ruff.toml: the lint config changed"
        why = [{"flag": 1, "why": "the ticket asks for the new rule"}]
        with mock.patch.object(nf.ticket_review, "flags", lambda ticket, diff: [flag]):
            n = self.built({"message": "ok"}, red_flags=why)
        self.assertEqual(
            n.tickets.data["1"]["redFlags"],
            [{"flag": flag, "why": "the ticket asks for the new rule"}],
        )

    def test_by_hand_criteria_are_kept_with_their_command(self):
        ticket = (
            "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] `sum(1, 2)` returns 3\n"
            "- [ ] Checked by hand: `npm run demo` shows the sum\n"
            "- [ ] A manual look at the page shows it\n"
        )
        n = self.built({"message": "ok"}, files={nf.handoff("ticket"): ticket})
        self.assertEqual(
            n.tickets.data["1"]["byHand"],
            [
                {
                    "criterion": "Checked by hand: `npm run demo` shows the sum",
                    "command": "npm run demo",
                },
                {"criterion": "A manual look at the page shows it", "command": ""},
            ],
        )

    def test_a_by_hand_criterion_takes_the_ticket_notes_one_allowed_check(self):
        ticket = (
            "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] Checked by hand on the real data\n\n"
            "## Comment by owner\n\n## night-flow ticket notes\n"
            "Allowed check: `npm run bench` on a copy of the data; may start the API\n"
        )
        n = self.built({"message": "ok"}, files={nf.handoff("ticket"): ticket})
        self.assertEqual(
            n.tickets.data["1"]["byHand"],
            [{"criterion": "Checked by hand on the real data", "command": "npm run bench"}],
        )

    def test_each_owner_check_of_the_ticket_notes_is_kept_whatever_its_criterion_says(self):
        """#450: prep gives the owner a check its criterion doesn't call by hand; it is kept,
        once per ticket and check (by its criterion), beside the criteria marked by hand."""
        ticket = (
            "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] `sum(1, 2)` returns 3\n"
            "- [ ] [slow] `npm run e2e` passes on the full data\n"
            "- [ ] [by hand] `npm run demo` shows the sum\n\n"
            "## Comment by owner\n\n## night-flow ticket notes\n"
            "Owner check: [slow] `npm run e2e` passes on the full data\n"
            "Owner check: `npm run demo` shows the sum\n"
            "Owner check: `npm run demo` shows the total too\n"
            "Owner check: the chart reads well on a phone\n"
        )
        n = self.built({"message": "ok"}, files={nf.handoff("ticket"): ticket})
        self.assertEqual(
            n.tickets.data["1"]["byHand"],
            [
                {"criterion": "[by hand] `npm run demo` shows the sum", "command": "npm run demo"},
                {
                    "criterion": "[slow] `npm run e2e` passes on the full data",
                    "command": "npm run e2e",
                },
                {"criterion": "`npm run demo` shows the total too", "command": "npm run demo"},
                {"criterion": "the chart reads well on a phone", "command": ""},
            ],
        )

    def test_owner_checks_come_only_from_the_latest_notes_comment(self):
        """#450: the issue's own text, or an older notes comment, gives the owner nothing."""
        ticket = (
            "# #1 Sum\n\nOwner check: `npm run a` from the issue text\n\n"
            "## night-flow ticket notes\nOwner check: `npm run b` from the issue text too\n\n"
            "## Comment by owner\n\n## night-flow ticket notes\nOwner check: an old one\n\n"
            "## Comment by owner\n\nOwner check: a plain comment\n\n"
            "## Comment by owner\n\n## night-flow ticket notes\nOwner check: the latest one\n"
        )
        n = self.built({"message": "ok"}, files={nf.handoff("ticket"): ticket})
        self.assertEqual(
            n.tickets.data["1"]["byHand"], [{"criterion": "the latest one", "command": ""}]
        )


class PartialTicket(unittest.TestCase):
    """#251: the build agent marks a ticket partial; its PR closes nothing, its issue stays
    open after the merge, and the report says why."""

    WHY = "only the parser; the CLI part is left"

    def partial(self, pr_md=None, verdict=None):
        def agent(num, wt, prompt, kind, **kw):
            if kind == "build" and pr_md:
                (wt / nf.handoff("pr")).write_text(pr_md)
            out = {"status": "done", "message": "Adds the parser."}
            return {**out, "partial": self.WHY} if kind == "build" else out

        return build(claude=agent, verdict=verdict)

    def test_the_ticket_review_reads_the_partial_claim(self):
        n = self.partial(verdict="confirmed")
        self.assertIn(self.WHY, n.partial_seen[0])
        self.assertEqual(n.tickets.data["1"]["partial"], self.WHY)
        self.assertEqual(n.github.sent("issue close"), [])
        # the first look's only: no agent after it finds it
        self.assertFalse((n.folder.worktree(1) / nf.handoff("partial")).exists())

    def test_a_partial_claim_the_review_rejects_closes_the_issue(self):
        n = self.partial(verdict="rejected")
        body = n.flow.merging.run.call_args.args[1].body
        self.assertTrue(body.startswith("Closes #1\n\n"), body)
        self.assertEqual(len(n.github.sent("issue close 1")), 1)
        self.assertEqual(n.tickets.data["1"]["partial"], "")
        line = f"#1 ticket review: the change does the whole ticket, not partial ({self.WHY})"
        self.assertEqual(n.kinds[line], "claim")  # its own styled line (principle 4)

    def test_a_ticket_with_no_partial_claim_gives_the_review_none(self):
        n = build()
        self.assertEqual(n.partial_seen, [None])

    def test_the_ticket_review_s_schema_offers_partial(self):
        self.assertEqual(
            nf.REVIEW_SCHEMA["properties"]["partial"]["enum"], ["confirmed", "rejected"]
        )
        self.assertNotIn("partial", nf.REVIEW_SCHEMA["required"])

    def test_the_ticket_review_skill_names_the_partial_claim(self):
        text = (PLUGIN / "skills" / "ticket-review" / "SKILL.md").read_text()
        self.assertIn(nf.handoff("partial"), text)
        self.assertIn("`partial`: `confirmed`", text)

    def test_a_partial_ticket_s_pr_closes_nothing_and_its_issue_stays_open(self):
        n = self.partial()
        body = n.flow.merging.run.call_args.args[1].body
        self.assertTrue(body.startswith("Part of #1\n\n"), body)
        self.assertNotIn("Closes", body)
        self.assertEqual(n.github.sent("issue close"), [])

    def test_a_closing_keyword_in_the_agent_s_pr_md_is_not_kept(self):
        n = self.partial("## Summary\n\nFixes #1 in part. Resolves: #1.\n")
        body = n.flow.merging.run.call_args.args[1].body
        for word in ("Fixes #1", "Resolves: #1", "Closes"):
            self.assertNotIn(word, body)
        self.assertIn("Part of #1 in part.", body)

    def test_the_build_agent_s_schema_offers_partial(self):
        n = self.partial()
        (call,) = [c for c in n.agent_runs.launch.calls if c.kind == "build"]
        self.assertIn("partial", call.schema["properties"])
        self.assertNotIn("partial", call.schema["required"])

    def test_the_report_lists_it_merged_but_still_open_with_the_reason(self):
        n = self.partial()
        report = nf.render_report(n.state)
        merged = report.split("## Merged (1)\n", 1)[1].split("\n", 1)[0]
        self.assertIn(f"issue still open: {self.WHY}", merged)

    def test_a_partial_ticket_merged_while_the_night_was_cut_off_stays_open(self):
        github = mock.Mock()
        github.json.return_value = {"state": "MERGED"}
        n = fix_night(state=Path(tempfile.mkdtemp()), results={}, github=github)
        n.tickets.start(1, title="a", branch="ticket/1")
        n.tickets.note(1, pr="https://pr/1", partial=self.WHY)
        with mock.patch.object(nf.process, "try_run"):  # no git on the real repo
            n.cleanup.retry_cut_off()
        closes = [c for c in n.github.try_gh.call_args_list if c[0][:2] == ("issue", "close")]
        self.assertEqual(closes, [])
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_the_ticket_skill_names_the_partial_field(self):
        text = (PLUGIN / "skills" / "ticket" / "SKILL.md").read_text()
        self.assertIn("`partial`", text)


class ReviewFixOutsideBudget(unittest.TestCase):
    """The README's maxFixTries: the ticket review's one fix try takes nothing from the fix
    budget, so CI and a rebase still get every try."""

    def test_a_review_fix_leaves_the_fix_budget_whole(self):
        n = build(reviews=(["a.js:1 wrong"], []), maxFixTries=1)
        self.assertIn("review-fix", [c.args[0].STEP.run for c in n.steps_run])
        budget = n.flow.merging.run.call_args.args[3].budget  # its TicketFixes
        self.assertEqual((budget.agents, dict(budget.used)), (0, {}))
        readme = (PLUGIN / "README.md").read_text()
        self.assertIn("The ticket review's findings get one fix try of their own, outside", readme)


class TicketStart(unittest.TestCase):
    """#321, #437: every step of a ticket runs on a record whose start is the night start tag,
    so a fix step tells the tests the night found from those it (or an earlier ticket) added."""

    def test_each_step_of_a_ticket_starts_from_the_night_start_tag(self):
        n = build(reviews=(["a.js:1 wrong"], []))
        steps = [c.args[0].STEP.run for c in n.steps_run]
        self.assertEqual(steps, ["tests", "build", "ticket-review", "review-fix", "ticket-review"])
        starts = {c.args[1].start for c in n.steps_run}
        self.assertEqual(starts, {nf.night_start_tag(n.of.date)})


class SameNightTests(unittest.TestCase):
    """#437: a test file an earlier ticket of the night added is no existing test: a later
    ticket's fix that extends it goes on, and the ticket review still sees it as a red flag."""

    EARLIER = "test/earlier.test.js"

    def setUp(self):
        _, _, self.top = cloned(self, {"app.js": "x = 1\n"})
        git("tag", nf.night_start_tag("2026-12-06"), cwd=self.top)  # as the night's open does
        commit(self.top, {self.EARLIER: NEW_TEST}, "#1 (merged tonight)")
        git("push", "-q", "origin", "HEAD:refs/heads/night/2026-12-06", cwd=self.top)
        nf.exclude_worktree_extras()
        self.flags = []

    def agent(self, num, wt, prompt, kind, **kw):
        out = {"status": "done", "message": "ok", "findings": []}
        if kind == "tests":
            commit(wt, {"test/two.test.js": NEW_TEST}, "test: #2")
        elif kind == "build":
            commit(wt, {"app.js": "x = 2\n"}, "build (#2)")
        elif kind == "review-fix":  # #1's test changes for #2
            commit(wt, {self.EARLIER: NEW_TEST.replace("toBe(3)", "toEqual(3)")}, "fix")
        elif kind == "ticket-review" and not self.flags:
            self.flags.append("")
            out["findings"] = ["app.js:1 x should be 2 for #2"]
        elif kind == "ticket-review":
            self.flags.append((wt / nf.handoff("red-flags")).read_text())
            out["redFlags"] = [{"flag": 1, "why": "#2 extends #1's test"}]
        return out

    def test_a_fix_that_extends_an_earlier_tickets_test_goes_on_and_shows_as_a_red_flag(self):
        n = fix_night(state=self.top.parent / "state", results={}, github=FakeGitHub())
        n.say.warn = lambda *a, **k: None

        def write_ticket(num, wt, snap):
            (wt / ".night-flow").mkdir()
            (wt / nf.handoff("ticket")).write_text(TESTABLE_TICKET)

        n.files.write_ticket = write_ticket
        fake_agents(n, answering(self.agent))
        n.flow.merging.run = mock.Mock(return_value="https://pr/2")
        ticket_on(n, nf.Candidate(2, "Two"))
        self.assertEqual(n.tickets.data["2"]["status"], "merged", n.tickets.data["2"])
        self.assertIn(
            f"`{self.EARLIER}`: removes or changes 1 line of a test an earlier ticket added "
            "tonight",
            self.flags[-1],
        )


class FixRunsOnTheTicketsSettings(unittest.TestCase):
    """A ticket's model label reaches its CI fix and rebase runs, not only its build."""

    def test_the_ci_fix_and_the_rebase_run_on_the_ticket_s_settings(self):
        n = fix_night(github=FakeGitHub())
        n.view.thread = mock.Mock()
        n.agent_runs.step = mock.Mock(return_value=nf.Outcome({"status": "done"}, None))
        fixes = nf.TicketFixes.of({**n.of.cfg, "model": nf.SONNET})
        ticket = nf.Ticket(1, Path(tempfile.mkdtemp()), "ticket/1-x", None)
        red = [{"name": "e2e", "link": "x/runs/5/job/1"}]
        rebased = iter([1, 0, 0])  # the rebase conflicts, the abort, then HEAD is on the base
        with (
            mock.patch.object(
                nf.merge_flow, "mark", mock.Mock(return_value=nf.Mark("abc", frozenset()))
            ),
            mock.patch.object(nf.process, "run", mock.Mock(return_value="")),
            mock.patch.object(
                nf.process,
                "try_run",
                lambda *a, **k: subprocess.CompletedProcess(a, next(rebased), "", ""),
            ),
        ):
            n.flow.merging.fix_ci(ticket, red, {}, fixes)
            n.flow.merging.rebase(ticket, {}, fixes)
        runs = n.agent_runs.step.call_args_list
        self.assertEqual([c.args[0].STEP.run for c in runs], ["ci-fix", "rebase"])
        self.assertEqual([c.kwargs["cfg"]["model"] for c in runs], [nf.SONNET, nf.SONNET])


class PartialClaim(unittest.TestCase):
    """The build's partial claim, as the script keeps it after the ticket review answers it."""

    def test_rejected_drops_it_confirmed_or_no_answer_keeps_it(self):
        why = "only the parser"
        self.assertEqual(nf.kept_claim(why, {"partial": "rejected"}), "")
        self.assertEqual(nf.kept_claim(why, {"partial": "confirmed"}), why)
        self.assertEqual(nf.kept_claim(why, {}), why)
        self.assertEqual(nf.kept_claim("", {"partial": "confirmed"}), "")


class NightPid(unittest.TestCase):
    """A night is seen as running from its start: its pid is written before the preflight, so a
    second `start` during the preflight or the queue read doesn't open a night `<date>-2`."""

    def test_the_pid_is_written_before_the_preflight(self):
        n = fix_night(results={})
        seen = []
        n.opener.preflight = lambda: seen.append(dict(n.tickets.night))
        n.opener.open = mock.Mock(side_effect=SystemExit("STOP"))
        with self.assertRaises(SystemExit):
            n.flow.open_night()
        self.assertEqual(seen, [{"pid": os.getpid(), "repo": n.of.repo}])


class FixedE2ePorts(unittest.TestCase):
    """#263: agents start no servers, so a port in the e2e config is no concern of the night's:
    a taken one neither stops a ticket nor warns (#226 is gone)."""

    def test_a_taken_fixed_port_lets_the_ticket_run(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen()
        self.addCleanup(s.close)
        port = s.getsockname()[1]
        config = f"webServer: {{ url: 'http://localhost:{port}', reuseExistingServer: true }}"
        n = build(files={"playwright.config.ts": config})
        self.assertTrue(n.agent_runs.launch.calls)
        self.assertFalse([x for x in n.lines if re.search(r"\bport\b", x, re.I)], n.lines)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")


class SharedRules(unittest.TestCase):
    """#208: the rules every night agent shares (handoff files, already-failing tests, the
    temp folder, follow-ups) are added once to each agent's prompt, not repeated in skills."""

    SKILLS = ("tests", "ticket", "fix", "review", "ticket-review")

    def assert_once(self, prompts):
        self.assertTrue(prompts)
        for prompt in prompts:
            self.assertEqual(prompt.count(nf.NIGHT_RULES), 1, prompt)

    def test_each_ticket_agent_gets_the_rules_once(self):
        n = build(reviews=(["a.js:1 (spec): x"], []))  # a finding, its fix, a second look
        runs = n.agent_runs.launch.calls
        self.assertEqual(
            [c.kind for c in runs],
            ["tests", "build", "ticket-review", "review-fix", "ticket-review"],
        )
        self.assert_once([c.prompt for c in runs])
        self.assertTrue(runs[1].prompt.startswith("/night-flow:ticket 1\n"))

    def test_the_night_review_and_its_fix_get_the_rules_once(self):
        r = ReviewFix()
        n = r.review(list(r.FINDINGS), fix_review=False)
        self.assertEqual(len(n.prompts), 2)  # the review and its fix
        self.assert_once(n.prompts)
        n = r.night()
        r.fix(n)
        self.assert_once([n.agent_runs.launch.calls[-1].prompt])

    REPO_RULES = "Follow the repo's checks and coding rules"

    def test_every_agent_s_prompt_says_which_repo_rules_apply_at_night_once(self):
        # #257: checks and coding rules apply; the repo's PR procedure is night-flow's job
        n = build(reviews=(["a.js:1 (spec): x"], []))
        r = ReviewFix()
        review = r.review(list(r.FINDINGS), fix_review=False)
        prompts = [c.prompt for c in n.agent_runs.launch.calls] + review.prompts
        for prompt in prompts:
            self.assertEqual(prompt.count(self.REPO_RULES), 1, prompt)
        for part in ("claims", "`Closes`", "attribution line", "publishes", "PR procedure"):
            self.assertIn(part, nf.NIGHT_RULES)

    def test_a_pr_body_ends_with_night_flow_s_line_only(self):
        # #257, #263: an AGENTS.md asks agents to sign; the build agent skips the repo's PR
        # procedure, as its prompt says, and night-flow signs once with its own line
        rule = "End every PR body with `🤖 Generated by an agent`.\n"

        def builder(num, wt, prompt, kind, **kw):
            if kind == "build":
                text = "## Summary\n\nAdds sum.\n"
                if "skip the repo's PR procedure" not in prompt:
                    text += "\n🤖 Generated by an agent\n"  # what AGENTS.md asks for
                (wt / ".night-flow" / "pr.md").write_text(text)
            return {"status": "done", "message": "ok"}

        n = build(claude=builder, files={"AGENTS.md": rule})
        published = nf.signed(
            n.flow.merging.run.call_args.args[1].body
        )  # as to_merged opens the PR (#119)
        self.assertEqual(published.splitlines()[-1], nf.ATTRIBUTION)
        self.assertEqual(published.count(nf.ATTRIBUTION), 1, published)
        self.assertNotIn("Generated by an agent", published)

    def test_the_rules_name_what_each_skill_no_longer_repeats(self):
        for part in (
            ".night-flow/ticket.md",
            "Don't fetch issues from GitHub",
            ".night-flow/already-failing.md",
            "$TMPDIR",
            "never chained",
            "`followUps`",
        ):
            self.assertIn(part, nf.NIGHT_RULES)
        for name in self.SKILLS:
            text = (PLUGIN / "skills" / name / "SKILL.md").read_text()
            for repeated in ("followUps", "$TMPDIR", "already-failing.md", "Don't fetch issues"):
                self.assertNotIn(repeated, text, f"{name}: {repeated}")


class FastChecksOnly(unittest.TestCase):
    """#289: CI is the judge. Every night agent runs fast checks only; none is asked to run
    e2e or the full suite, and the test writer only writes its tests."""

    SKILLS = ("tests", "ticket", "fix", "review", "ticket-review", "morning", "ci-fix", "rebase")
    FULL = re.compile(r"full (test )?suite|run the suite|run (the )?e2e", re.I)

    def fix_prompts(self):
        """The CI-fix and rebase agents' prompts, as the flow writes them."""
        github = mock.Mock()
        github.try_gh = mock.Mock(return_value="")
        n = fix_night(github=github)
        n.view.thread = mock.Mock()
        n.agent_runs.step = mock.Mock(return_value=nf.Outcome({"status": "done"}, None))
        wt = Path(tempfile.mkdtemp())
        with mock.patch.object(
            nf.merge_flow, "mark", mock.Mock(return_value=nf.Mark("abc", frozenset()))
        ):
            n.flow.merging.fix_ci(
                nf.Ticket(1, wt, "ticket/1-x", None),
                [{"name": "e2e", "link": "x/runs/5/job/1"}],
                {},
                nf.TicketFixes(n.of.cfg, nf.FixBudget(2, 4)),
            )
        rebased = iter([1, 0, 0])  # the rebase conflicts, the abort, then HEAD is on the base

        def git(*args, **kw):
            return subprocess.CompletedProcess(args, next(rebased), "", "")

        with (
            mock.patch.object(nf.process, "run", mock.Mock(return_value="")),
            mock.patch.object(nf.process, "try_run", git),
        ):
            self.assertIsNone(
                n.flow.merging.rebase(
                    nf.Ticket(1, wt, "ticket/1-x", None), {}, nf.TicketFixes.of(n.of.cfg)
                )
            )
        runs = n.agent_runs.step.call_args_list
        self.assertEqual([c.args[0].STEP.run for c in runs], ["ci-fix", "rebase"])
        briefs = [c.args[0].brief(c.args[1], **c.kwargs["facts"]) for c in runs]
        return [f"/night-flow:{b.skill} 1\n\n{b.line}" for b in briefs]

    def agent_texts(self):
        n = build(reviews=(["a.js:1 (spec): x"], []))
        r = ReviewFix()
        review = r.review(list(r.FINDINGS), fix_review=False)
        prompts = [c.prompt for c in n.agent_runs.launch.calls] + review.prompts
        skills = [(PLUGIN / "skills" / s / "SKILL.md").read_text() for s in self.SKILLS]
        return prompts, prompts + self.fix_prompts() + skills

    def test_every_agent_prompt_carries_the_rule(self):
        rule = "Run fast checks only (lint, types, the unit tests for the files you touched)"
        self.assertIn(rule, nf.NIGHT_RULES)
        self.assertIn("CI runs e2e and the full suite", nf.NIGHT_RULES)
        prompts, _ = self.agent_texts()
        self.assertEqual(len(prompts), 7)  # tests, build, review, fix, review; night review, fix
        for prompt in prompts:
            self.assertEqual(prompt.count(rule), 1, prompt)

    def test_every_agent_prompt_says_to_wait_for_its_checks_in_the_foreground(self):
        # #417: a turn that ends while a background check runs gets a forced answer
        rule = "Run every check in the foreground and wait for it to finish"
        self.assertIn(
            "never end your turn while a background command is still running", nf.NIGHT_RULES
        )
        prompts, _ = self.agent_texts()
        for prompt in prompts:
            self.assertEqual(prompt.count(rule), 1, prompt)

    def test_no_agent_is_asked_to_run_e2e_or_the_full_suite(self):
        _, texts = self.agent_texts()
        for text in texts:
            for sentence in re.split(r"(?<=[.;:])\s+", bare(text)):
                if self.FULL.search(sentence):
                    self.assertIn("CI run", sentence, sentence)  # only CI runs them

    def test_the_test_writer_only_writes_its_tests(self):
        text = (PLUGIN / "skills" / "tests" / "SKILL.md").read_text()
        self.assertNotRegex(text, r"(?i)\brun the (suite|tests)\b")


class NoTests(unittest.TestCase):
    """#95: a test writer that finds nothing to test answers no-tests, and the builder still
    runs, but only when the ticket marks every criterion by hand."""

    def build(self, ticket, empty=("tests",)):
        """A night whose test writer, starting on a ticket a test can check, turns the ticket
        file into `ticket` and answers no-tests; the agent runs of the kinds in `empty` commit
        nothing."""

        def agent(num, wt, prompt, kind, **kw):
            if kind == "tests":
                (wt / nf.handoff("ticket")).write_text(ticket)
                return {"status": "no-tests", "message": "every criterion is by hand"}
            return {"status": "done", "message": "ok"}

        return build(claude=agent, empty=empty)

    def test_a_test_writer_that_rewrites_the_ticket_to_by_hand_still_stops(self):
        # #321: the script skips the test writer itself; it reads the criteria before the run
        n = self.build(BY_HAND_TICKET)
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertIn("naming no existing test for", n.tickets.data["1"]["reason"])
        self.assertNotIn("noTests", n.tickets.data["1"])

    def test_a_ticket_file_all_by_hand_skips_the_test_writer(self):
        # #321: the script sees it from the ticket file: no test writer run to wait for
        n = build(files={nf.handoff("ticket"): BY_HAND_TICKET})
        self.assertEqual(
            agent_runs(n),
            [("/night-flow:ticket 1", "build"), ("/night-flow:ticket-review 1", "ticket-review")],
        )
        note = (n.state / "wt" / "1" / nf.handoff("no-test-writer")).read_text()
        self.assertIn("Write no acceptance tests", note)
        self.assertEqual(n.flow.merging.run.call_args.args[2], {})  # no acceptance tests to guard
        self.assertEqual(n.tickets.data["1"]["status"], "merged")
        self.assertIs(n.tickets.data["1"]["noTests"], True)
        self.assertIn("#1 test writer skipped: every acceptance criterion is by hand", n.lines)
        self.assertIn(
            "no automated tests: criteria are by hand; the test writer was skipped",
            nf.render_report(n.state),
        )

    def test_no_tests_with_a_commit_stops_the_ticket(self):
        # what it committed would go to the build unguarded
        n = self.build(BY_HAND_TICKET, empty=())
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.tickets.data["1"]["kind"], "tests-changed")
        self.assertIn("the test writer said no-tests but committed", n.tickets.data["1"]["reason"])

    def test_a_criterion_not_by_hand_stops_the_ticket(self):
        n = self.build(BY_HAND_TICKET + "- [ ] `sum(1, 2)` returns 3\n")
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertIn("naming no existing test for", n.tickets.data["1"]["reason"])

    def test_no_criteria_at_all_stops_the_ticket(self):
        n = self.build("# #1 Sum\n\nShow the sum.\n")
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")

    def test_the_test_writer_may_answer_no_tests(self):
        n = self.build(BY_HAND_TICKET)
        schema = n.agent_runs.launch.calls[0].schema
        self.assertIn("no-tests", schema["properties"]["status"]["enum"])
        # the builder and the review answer only done, question or blocked
        self.assertNotIn("no-tests", nf.STATUS_SCHEMA["properties"]["status"]["enum"])

    def test_criteria_from_the_issue_and_comments(self):
        text = (
            "# #1 Sum\n\n## Acceptance criteria\n\n- one\n1. two\n\n## Notes\n\n- not one\n"
            "\n## Comment by owner\n\n- [x] three\n"
        )
        self.assertEqual(nf.criteria(text), ["one", "two", "three"])

    def test_by_hand_markers(self):
        self.assertTrue(nf.all_by_hand(BY_HAND_TICKET))
        self.assertTrue(nf.all_by_hand("- [ ] Manually check the colour\n"))
        self.assertFalse(nf.all_by_hand("- [ ] Handles an empty list\n"))
        self.assertFalse(nf.all_by_hand("no list here"))


class TicketLabels(unittest.TestCase):
    """#62: a ticket's labels set its model and test writer, for that ticket only."""

    build = TestWriterSwitch.build

    REVIEW = ("ticket-review", nf.SONNET)  # the ticket review runs on the ticket's model too

    def models(self, n):
        """(kind, model) of each agent run, from the --model it got; a run without its own cfg
        uses the night's."""
        return [(c.kind, c.model) for c in n.agent_runs.launch.calls]

    def test_no_labels_runs_every_agent_on_model(self):
        n = self.build(model="m-night")
        self.assertEqual(
            self.models(n),
            [("tests", "m-night"), ("build", "m-night"), ("ticket-review", "m-night")],
        )
        self.assertEqual(n.tickets.data["1"]["setup"], {"tests": "m-night", "build": "m-night"})

    def test_model_sonnet_label_runs_tests_and_build_on_sonnet(self):
        n = self.build(labels=["night-flow:tonight", "night-flow:model-sonnet"])
        self.assertEqual(self.models(n), [("tests", nf.SONNET), ("build", nf.SONNET), self.REVIEW])
        self.assertEqual(n.tickets.data["1"]["setup"], {"tests": nf.SONNET, "build": nf.SONNET})

    def test_the_review_fix_and_its_second_look_run_on_the_tickets_model(self):
        # as #377 made the CI fix and rebase: a ticket's model-sonnet label holds for its review
        n = build(labels=["night-flow:model-sonnet"], reviews=([TicketReview.F1], []), model="m")
        self.assertEqual(
            self.models(n),
            [
                ("tests", nf.SONNET),
                ("build", nf.SONNET),
                ("ticket-review", nf.SONNET),
                ("review-fix", nf.SONNET),
                ("ticket-review", nf.SONNET),
            ],
        )

    def test_tests_off_label_skips_the_test_writer(self):
        n = self.build(labels=["night-flow:tests-off"])
        self.assertEqual([c.kind for c in n.agent_runs.launch.calls], ["build", "ticket-review"])
        self.assertTrue((n.state / "wt" / "1" / ".night-flow" / "no-test-writer.md").exists())
        self.assertEqual(n.flow.merging.run.call_args.args[2], {})
        self.assertIsNone(n.tickets.data["1"]["setup"]["tests"])

    def test_labels_change_one_ticket_only(self):
        n = self.build(labels=["night-flow:model-sonnet", "night-flow:tests-off"])
        self.assertEqual(n.of.cfg["model"], nf.DEFAULTS["model"])
        self.assertEqual(nf.ticket_cfg(n.of.cfg, ["night-flow:model-sonnet"])["model"], nf.SONNET)
        self.assertEqual(self.models(n)[-1], self.REVIEW)  # the review runs on the ticket's
        self.assertEqual(self.build().tickets.data["1"]["setup"]["tests"], nf.DEFAULTS["model"])

    def test_an_unknown_night_flow_label_is_ignored_with_a_log_line(self):
        n = self.build(labels=["night-flow:tonight", "night-flow:model-sonet", "lane:a", "bug"])
        self.assertEqual(
            self.models(n),
            [(k, nf.DEFAULTS["model"]) for k in ("tests", "build", "ticket-review")],
        )
        self.assertIn("#1 ignoring unknown label(s): night-flow:model-sonet", n.lines)
        self.assertEqual(
            nf.unknown_labels(["night-flow:tonight", "night-flow:nightly"]),
            ["night-flow:nightly"],
        )

    def test_a_stop_label_an_earlier_night_left_is_no_unknown_label(self):
        # #228: night-flow:stopped is the script's own label
        n = self.build(labels=["night-flow:tonight", "night-flow:stopped"])
        self.assertFalse([x for x in n.lines if "unknown label" in x], n.lines)

    def test_the_report_shows_each_tickets_setup(self):
        n = self.build(labels=["night-flow:model-sonnet", "night-flow:tests-off"])
        report = nf.render_report(n.state)
        self.assertIn(f"[no test agent, code agent {nf.SONNET}]", report)
        n = self.build()
        report = nf.render_report(n.state)
        self.assertIn(
            f"[test agent {nf.DEFAULTS['model']}, code agent {nf.DEFAULTS['model']}]", report
        )


class TicketReview(unittest.TestCase):
    """#7: a fresh review of each ticket's own change before its push."""

    F1, F2 = "sum.js:4 standards: a magic number", "sum.js:9 spec: an empty list throws"
    REVIEW = ("/night-flow:ticket-review 1", "ticket-review")
    FIX = "review-fix"

    def wt(self, n):
        return n.state / "wt" / "1"

    def test_a_clean_review_ships_and_reads_only_the_tickets_diff(self):
        n = build()
        self.assertEqual(agent_runs(n)[-1], self.REVIEW)
        self.assertEqual(n.agent_runs.launch.calls[-1].schema, nf.REVIEW_SCHEMA)
        self.assertIn(("git", "diff", "origin/night/2026-12-06...HEAD"), n.git)
        self.assertEqual((self.wt(n) / nf.handoff("diff")).read_text(), "+the ticket's change\n")
        self.assertEqual(n.tickets.data["1"]["review"], [])
        self.assertEqual(n.tickets.data["1"]["status"], "merged")
        n.flow.merging.run.assert_called_once()

    def test_the_pr_body_shows_the_review_message_folded(self):
        # its criteria map, readers and possible smells reach the PR's reader, not run files only
        n = build()
        body = n.flow.merging.run.call_args.args[1].body
        self.assertIn(
            "<details><summary>Ticket review, first look: no finding it lists stands, or the PR "
            "would not be open</summary>\n\n# Review\n\n</details>",
            body,
        )
        self.assertLess(body.index("Ticket review"), body.index("Opened by night-flow"))

    def test_after_a_fix_the_pr_body_shows_the_first_looks_full_review(self):
        # the second look checks only the findings: the first look holds the criteria map
        n = build(reviews=([self.F1], []))
        body = n.flow.merging.run.call_args.args[1].body
        self.assertEqual(
            body.count(
                "<summary>Ticket review, first look: no finding it lists stands, or the PR would "
                "not be open</summary>"
            ),
            1,
        )

    def test_findings_get_one_fix_try_then_a_second_look_then_ship(self):
        n = build(reviews=([self.F1, self.F2], []))
        runs = agent_runs(n)
        self.assertEqual(runs[2:], [self.REVIEW, runs[3], self.REVIEW])
        self.assertEqual(runs[3][1], self.FIX)
        self.assertIn("review-findings.md", runs[3][0])
        self.assertIn(f"1. {self.F1}\n2. {self.F2}\n", n.findings_seen[-1])
        # kept for later fix agents (CI, rebase), as context
        self.assertIn(f"1. {self.F1}", (self.wt(n) / nf.handoff("review-findings")).read_text())
        self.assertEqual(n.tickets.data["1"]["reviewAfterFix"], [])
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_a_finding_that_points_at_no_real_line_is_dropped_from_the_fix_and_logged(self):
        nowhere = "sum.js:42 spec: an off-by-one"
        gone = "lib/gone.js:1 standards: a long line"
        n = build(reviews=([self.F1, nowhere, gone], []))
        self.assertIn(f"1. {self.F1}\n", n.findings_seen[-1])
        self.assertNotIn("sum.js:42", n.findings_seen[-1])
        self.assertNotIn("gone.js", n.findings_seen[-1])
        self.assertIn(
            f"#1 ticket review finding dropped, sum.js:42 is no line here: {nowhere}", n.lines
        )
        self.assertIn(
            f"#1 ticket review finding dropped, lib/gone.js:1 is no line here: {gone}", n.lines
        )
        line = f"#1 ticket review finding dropped, sum.js:42 is no line here: {nowhere}"
        self.assertEqual(n.kinds[line], "claim")  # its own styled line (principle 4)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_only_findings_that_point_nowhere_stop_the_ticket_with_no_fix(self):
        # #320: a dropped finding leaves only the fix's input; the ticket doesn't ship past it
        nowhere = "sum.js:42 spec: an off-by-one"
        n = build(reviews=([nowhere],))
        self.assertNotIn(self.FIX, [r[1] for r in agent_runs(n)])
        n.flow.merging.run.assert_not_called()
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertIn(nowhere, n.tickets.data["1"]["reason"])

    def test_the_second_look_judges_every_finding_the_dropped_ones_too(self):
        # #320: the fix reads only F1, but the stop decision uses all the review's findings
        nowhere = "sum.js:42 spec: an off-by-one"
        n = build(reviews=([self.F1, nowhere], [nowhere]))
        self.assertNotIn(nowhere, n.findings_seen[-1])
        self.assertIn(f"2. {nowhere}", n.review_findings_seen[-1])
        n.flow.merging.run.assert_not_called()
        self.assertIn(nowhere, n.tickets.data["1"]["reason"])

    def test_findings_that_still_stand_stop_the_ticket_with_them_as_the_reason(self):
        n = build(reviews=([self.F1, self.F2], [self.F2]))
        n.flow.merging.run.assert_not_called()
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        reason = n.tickets.data["1"]["reason"]
        self.assertIn("still stand after a fix try", reason)
        self.assertIn(f"1. {self.F2}", reason)
        self.assertNotIn(self.F1, reason)
        self.assertEqual([r[1] for r in agent_runs(n)].count(self.FIX), 1)  # one fix try only

    def test_no_fix_tries_stops_at_the_first_findings(self):
        n = build(reviews=([self.F1],), maxFixTries=0)
        self.assertNotIn(self.FIX, [r[1] for r in agent_runs(n)])
        n.flow.merging.run.assert_not_called()
        self.assertIn(self.F1, n.tickets.data["1"]["reason"])

    def test_no_fix_tries_still_logs_a_finding_that_points_nowhere(self):
        # #320: the dropped line is logged whether or not a fix would run
        nowhere = "sum.js:42 spec: an off-by-one"
        n = build(reviews=([self.F1, nowhere],), maxFixTries=0)
        line = f"#1 ticket review finding dropped, sum.js:42 is no line here: {nowhere}"
        self.assertEqual(n.kinds.get(line), "claim")
        self.assertIn(nowhere, n.tickets.data["1"]["reason"])

    def review_with_no_fix_commit(self, second_look, fix_status="done", first=None):
        """ticket_review where the fix agent commits nothing (it thinks a finding is wrong)."""
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()
        (wt / "sum.js").write_text(TEN_LINES)  # where F1 points
        n = fix_night(state=wt, results={})
        n.flow.ticket_flow.reviewed = mock.Mock(
            side_effect=[
                ({"message": "# Review", "findings": first or [self.F1]}, {"t.js": [["x"]]}),
                ({"message": "# Review", "findings": second_look}, {"t.js": [["x"]]}),
            ]
        )
        fake_agents(n, {"status": fix_status, "message": "1 is wrong"})
        with mock.patch.object(
            nf.process, "run", lambda *c, cwd=None: "0" if "rev-list" in c else ""
        ):
            ticket = nf.Ticket(1, wt, "ticket/1-x", None)
            return n, raised(
                lambda: n.flow.ticket_flow.review(
                    ticket, nf.TicketFixes.of(n.of.cfg), {"t.js": [["x"]]}
                )
            )

    def test_a_fix_agent_may_decline_a_wrong_finding_and_the_second_look_decides(self):
        n, reason = self.review_with_no_fix_commit(second_look=[])
        self.assertIsNone(reason)
        self.assertEqual(n.flow.ticket_flow.reviewed.call_count, 2)
        n, reason = self.review_with_no_fix_commit(second_look=[self.F1])
        self.assertIn(f"still stand after a fix try: 1. {self.F1}", reason)

    def test_a_blocked_fix_agent_stops_and_names_the_findings(self):
        n, reason = self.review_with_no_fix_commit(second_look=[], fix_status="blocked")
        self.assertIn("the review fix agent says blocked: 1 is wrong", reason)
        self.assertIn(self.F1, reason)
        n.flow.ticket_flow.reviewed.assert_called_once()  # no second look

    def test_a_blocked_fix_agent_names_every_finding_the_dropped_ones_too(self):
        nowhere = "sum.js:42 spec: an off-by-one"
        _, reason = self.review_with_no_fix_commit([], "blocked", first=[self.F1, nowhere])
        self.assertIn(f"2. {nowhere}", reason)

    def test_a_review_whose_test_run_rewrites_a_file_is_undone_and_ships(self):
        n = build(dirty=" M __snapshots__/sum.snap")
        self.assertIn(("git", "checkout", "--", "."), n.git)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_a_review_that_commits_stops_the_ticket(self):
        n = fix_night()
        fake_agents(n, {"status": "done", "message": "ok", "findings": []})
        heads = iter(["a", "b"])  # HEAD before the review, HEAD after it
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()

        def fake_run(*c, cwd=None):
            if "--git-path" in c:  # no rebase in progress
                return "no-rebase"
            return next(heads) if c[1] == "rev-parse" else ""

        with mock.patch.object(nf.process, "run", fake_run), self.assertRaises(nf.TicketStop) as e:
            n.flow.ticket_flow.reviewed(
                nf.Ticket(1, wt, "ticket/1-x", None), nf.TicketFixes.of(n.of.cfg), {}
            )[0]
        self.assertIn("the ticket review committed; it may only read the code", str(e.exception))

    def test_a_tree_already_dirty_before_the_review_is_not_its_doing(self):
        n = fix_night()
        fake_agents(n, {"status": "done", "message": "ok", "findings": []})
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()

        def dirty(*c, cwd=None):  # setup rewrote the lockfile before the review started
            return " M package-lock.json" if c[1] == "status" else "a"

        with mock.patch.object(nf.process, "run", dirty):
            self.assertEqual(
                n.flow.ticket_flow.reviewed(
                    nf.Ticket(1, wt, "ticket/1-x", None), nf.TicketFixes.of(n.of.cfg), {}
                )[0]["findings"],
                [],
            )

    def test_a_blocked_review_stops_the_ticket(self):
        n = fix_night()
        fake_agents(n, {"status": "blocked", "message": "empty diff"})
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()
        with (
            mock.patch.object(nf.process, "run", lambda *c, cwd=None: "x"),
            self.assertRaises(nf.TicketStop) as e,
        ):
            n.flow.ticket_flow.reviewed(
                nf.Ticket(1, wt, "ticket/1-x", None), nf.TicketFixes.of(n.of.cfg), {}
            )[0]
        self.assertIn("ticket review says blocked: empty diff", str(e.exception))


class RebaseTries(unittest.TestCase):
    """A real repo: the ticket and the night branch both change app.js (a conflict), and the
    acceptance test file test/app.test.js, which already existed: the ticket adds a test at
    the end, the night branch changes its first line (no conflict there)."""

    TEST = "test/app.test.js"

    def setUp(self):
        identity(self)  # every git call here commits, the fake agent's and the script's too
        self.prompts = []  # each rebase agent's prompt
        self.launch = None  # the fake agents of the latest rebase()
        root = Path(tempfile.mkdtemp())
        self.origin, self.wt = root / "origin", root / "wt"
        self.origin.mkdir()
        git("init", "-q", "-b", "night/2026-12-06", cwd=self.origin)
        commit(self.origin, {"app.js": "x = 1\n", self.TEST: TEST_LINES}, "base")
        git("clone", "-q", str(self.origin), str(self.wt), cwd=root)
        git("switch", "-qc", "ticket/1-x", cwd=self.wt)
        commit(self.wt, {self.TEST: TEST_LINES + "new\n"}, "test: acceptance tests for #1")
        commit(self.wt, {"app.js": "x = 2\n"}, "build (#1)")
        commit(
            self.origin,
            {"app.js": "x = 3\n", self.TEST: TEST_LINES.replace("t1\n", "T1\n")},
            "sibling",
        )
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(
            self.wt
        )  # the script fetches from the main checkout, which shares the worktree's .git

    def agent(self, test_edit=None, finish=True):
        """A fake rebase agent: rebases, resolves app.js, maybe edits the test, maybe finishes."""

        def claude(n, wt, prompt, kind, schema=None):
            self.prompts.append(prompt)  # the script started the rebase: the agent resolves it
            (wt / "app.js").write_text("x = 2\n")
            if test_edit:
                (wt / self.TEST).write_text(test_edit((wt / self.TEST).read_text()))
            git("add", "-A", cwd=wt)
            if finish:
                git("rebase", "--continue", cwd=wt)
            return {"status": "done", "message": "ok"}

        return answering(claude)

    def rebase(self, answer, **cfg):
        n = fix_night(**cfg)
        self.launch = fake_agents(n, answer)
        return raised(
            lambda: n.flow.merging.rebase(
                nf.Ticket(1, self.wt, "ticket/1-x", None),
                {self.TEST: [["new"]]},
                nf.TicketFixes.of(n.of.cfg),
            )
        )

    def test_resolved_without_touching_the_tests_goes_on(self):
        claude = self.agent()
        self.assertIsNone(self.rebase(claude))
        self.assertEqual(len(self.launch.calls), 1)
        self.assertEqual(
            (self.wt / self.TEST).read_text(), TEST_LINES.replace("t1\n", "T1\n") + "new\n"
        )

    def test_the_script_starts_the_rebase_and_the_brief_lists_its_conflicts(self):
        self.assertIsNone(self.rebase(self.agent()))
        self.assertIn("conflicts in: app.js", self.prompts[0])

    def test_a_rebase_out_of_tries_is_aborted(self):
        reason = self.rebase(self.agent(finish=False), maxFixTries=1)
        self.assertIn("1 tries", reason)
        self.assertFalse((self.wt / ".git" / "rebase-merge").exists())
        self.assertEqual(git("log", "-1", "--format=%s", cwd=self.wt), "build (#1)")

    def test_a_changed_acceptance_test_stops_at_once_and_is_named(self):
        claude = self.agent(test_edit=lambda t: t.replace("new\n", "weaker\n"))
        reason = self.rebase(claude)
        self.assertIn("rebase agent changed the acceptance tests", reason)
        self.assertIn(self.TEST, reason)
        self.assertEqual(len(self.launch.calls), 1)

    def test_at_most_max_fix_tries_runs_then_stop(self):
        claude = self.agent(finish=False)
        reason = self.rebase(claude, maxFixTries=2)
        self.assertEqual(len(self.launch.calls), 2)
        self.assertIn("2 tries", reason)

    def test_a_blocked_agent_stops_at_once(self):
        claude = {"status": "blocked", "message": "both sides rewrote it"}
        reason = self.rebase(claude, maxFixTries=3)
        self.assertEqual(len(self.launch.calls), 1)
        self.assertIn("both sides rewrote it", reason)

    def test_no_tests_to_guard_still_rebases(self):
        n = fix_night()
        fake_agents(n, self.agent())
        self.assertIsNone(
            n.flow.merging.rebase(
                nf.Ticket(1, self.wt, "ticket/1-x", None), {}, nf.TicketFixes.of(n.of.cfg)
            )
        )


class TestsChangedKind(unittest.TestCase):
    """#141: an agent that changes the acceptance tests stops its ticket as tests-changed, not
    as the problem it was fixing; test_stops has how a kind is recorded."""

    TEST = RebaseTries.TEST

    def setUp(self):
        RebaseTries.setUp(self)

    def test_a_fix_agent_that_changes_the_acceptance_tests_is_tests_changed(self):
        def claude(n, wt, prompt, kind, schema=None):
            (wt / self.TEST).write_text(TEST_LINES + "weaker\n")
            git("commit", "-qam", "fix", cwd=wt)
            return {"status": "done", "message": "ok"}

        github = mock.Mock()
        github.try_gh = mock.Mock(return_value="")
        n = fix_night(github=github)
        fake_agents(n, answering(claude))
        red = [{"name": "test", "link": "x/runs/5/job/1"}]
        (self.wt / ".night-flow").mkdir(exist_ok=True)  # the CI log goes there
        reason = raised(
            lambda: n.flow.merging.fix_ci(
                nf.Ticket(1, self.wt, "ticket/1-x", None),
                red,
                {self.TEST: [["new"]]},
                nf.TicketFixes(n.of.cfg, nf.FixBudget(2, 4)),
            )
        )
        self.assertTrue(reason.startswith("CI red (test); the CI fix agent changed"))  # as before
        gaps = gaps_of(stopped_on(reason))
        self.assertIn("An agent changed the acceptance tests", gaps)
        self.assertNotIn("CI went red on a PR", gaps)

    def test_a_fix_agent_that_deletes_another_test_is_tests_changed(self):
        # a fix that drops a test it didn't write would merge once CI is green
        commit(self.wt, {"test/other.test.js": "it('other')\n"}, "an older test")

        def drop(n, wt, prompt, kind, schema=None):
            git("rm", "-q", "test/other.test.js", cwd=wt)
            git("commit", "-qm", "fix: drop the flaky test", cwd=wt)
            return {"status": "done", "message": "ok"}

        github = mock.Mock()
        github.try_gh = mock.Mock(return_value="")
        n = fix_night(github=github)
        fake_agents(n, answering(drop))
        red = [{"name": "test", "link": "x/runs/5/job/1"}]
        (self.wt / ".night-flow").mkdir(exist_ok=True)  # the CI log goes there
        reason = raised(
            lambda: n.flow.merging.fix_ci(
                nf.Ticket(1, self.wt, "ticket/1-x", None),
                red,
                {self.TEST: [["new"]]},
                nf.TicketFixes(n.of.cfg, nf.FixBudget(2, 4)),
            )
        )
        self.assertIn(
            "the CI fix agent changed existing tests or CI workflows: test/other.test.js", reason
        )
        gaps = gaps_of(stopped_on(reason))
        self.assertIn("An agent changed the acceptance tests", gaps)
        self.assertNotIn("CI went red on a PR", gaps)

    def test_a_rebase_agent_that_changes_the_acceptance_tests_is_tests_changed(self):
        n = fix_night()
        fake_agents(n, RebaseTries.agent(self, test_edit=lambda t: t.replace("new\n", "weaker\n")))
        reason = raised(
            lambda: n.flow.merging.rebase(
                nf.Ticket(1, self.wt, "ticket/1-x", None),
                {self.TEST: [["new"]]},
                nf.TicketFixes.of(n.of.cfg),
            )
        )
        gaps = gaps_of(stopped_on(reason))
        self.assertEqual(list(gaps), ["An agent changed the acceptance tests"])
        self.assertIn(self.TEST, gaps["An agent changed the acceptance tests"])


class RequiredChecksAdd(unittest.TestCase):
    """#382: `requiredChecks` set in the per-repo file adds to the Actions checks: a red
    Actions check the list doesn't name still holds the merge."""

    PR = "https://github.com/o/r/pull/13"

    def test_a_red_actions_check_outside_the_list_still_blocks_the_merge(self):
        circle = {
            "__typename": "StatusContext",
            "context": "ci/circleci",
            "state": "SUCCESS",
            "targetUrl": "https://circleci.com/gh/o/r/1",
        }

        def e2e(run):
            return {
                "__typename": "CheckRun",
                "name": "e2e",
                "status": "COMPLETED",
                "conclusion": "FAILURE",
                "detailsUrl": f"https://github.com/o/r/actions/runs/{run}/job/1",
            }

        def view(run):
            return {
                "state": "OPEN",
                "mergeStateStatus": "BLOCKED",
                "headRefOid": "abc1234",
                "statusCheckRollup": [circle, e2e(run)],
            }

        github = FakeGitHub({"pr view": in_turn(view(5), view(6))})
        # set in the per-repo file, as check's command does: it once replaced the Actions checks
        sources = {**dict.fromkeys(nf.DEFAULTS, "default"), "requiredChecks": "per-repo"}
        n = fix_night(requiredChecks=["ci/circleci"], sources=sources, github=github)
        t = [0.0]
        with (
            mock.patch.object(nf.process, "clock", lambda: t[0]),
            mock.patch.object(nf.process, "pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            result = n.flow.merging.wait(nf.Ticket(1, Path("."), "ticket/1-x", self.PR))
        self.assertIsInstance(result, nf.ci_wait.Red)
        self.assertEqual([c["name"] for c in result.failed], ["e2e"])
        self.assertEqual(github.sent("pr merge"), [])


class StuckPr(unittest.TestCase):
    """A green PR GitHub won't merge stops its ticket, not the night (#106); the CI wait's
    own cases are in test_ci_wait."""

    PR = "https://github.com/o/r/pull/13"

    def test_the_stall_reaches_ship_as_a_ticket_reason(self):
        t = [0.0]
        view = {
            "state": "OPEN",
            "mergeStateStatus": "BLOCKED",
            "headRefOid": "abc1234",
            "statusCheckRollup": [GREEN],
        }
        github = FakeGitHub(
            {
                "pr create": self.PR,
                "pr view": view,
                "pr merge": RuntimeError("gh pr merge failed: blocked"),
            }
        )
        n = fix_night(requiredChecks=["test"], github=github)
        n.flow.merging.rebase = mock.Mock(return_value=None)
        with (
            mock.patch.object(nf.process, "run", lambda *c, cwd=None: ""),
            mock.patch.object(nf.process, "clock", lambda: t[0]),
            mock.patch.object(nf.process, "pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            pr, reason = merge(n, nf.Ticket(1, Path("."), "ticket/1-x", None), [])
        self.assertEqual(pr, self.PR)
        self.assertEqual(reason, f"{self.PR} not merged: GitHub refused the merge: blocked")

    def test_a_stuck_pr_stops_its_ticket_not_the_night(self):
        n = TestWriterSwitch.build(
            TestWriterSwitch(),
            to_merged=nf.Reason(nf.StopKind.UNMERGED, "https://pr/1 not merged"),
        )
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.stops.reasons, [])


class NotMergeable(unittest.TestCase):
    """#196: two tickets finish close together; the second one's merge call runs before GitHub
    marks its PR as conflicting, and GitHub refuses it as not mergeable. The CI wait calls that
    a conflict (test_ci_wait): the ticket rebases within its rebase budget."""

    PR = "https://github.com/o/r/pull/7"
    REFUSED = (
        "Pull request https://github.com/o/r/pull/7 is not mergeable: "
        "the merge commit cannot be cleanly created."
    )

    def night(self, github, **cfg):
        n = fix_night(state=Path(tempfile.mkdtemp()), github=github, **cfg)
        n.flow.merging.rebase = mock.Mock(return_value=None)
        n.say.note = mock.Mock()
        return n

    def to_merged_with_ci(self, refusals):
        """A green PR with CI; GitHub refuses its first `refusals` merges as not mergeable."""
        t, merged, tries = [0.0], [], [0]
        view = {
            "state": "OPEN",
            "mergeStateStatus": "BLOCKED",
            "headRefOid": "abc1234",
            "statusCheckRollup": [GREEN],
        }

        def merge_pr(args):
            tries[0] += 1
            if tries[0] <= refusals:
                return RuntimeError(f"gh pr merge failed: {self.REFUSED}")
            merged.append(args)
            return ""

        github = FakeGitHub(
            {
                "pr create": self.PR,
                "pr merge": merge_pr,
                "pr view": lambda args: dict(view, state="MERGED" if merged else "OPEN"),
            }
        )
        n = self.night(github, requiredChecks=["test"])
        with (
            mock.patch.object(nf.process, "run", lambda *c, cwd=None: "abc1234"),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.worktrees, "close_worktree", lambda *a: None),
            mock.patch.object(nf.process, "clock", lambda: t[0]),
            mock.patch.object(nf.process, "pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            n.fixes = nf.TicketFixes.of(n.of.cfg)
            pr, reason = merge(n, nf.Ticket(1, Path("."), "ticket/1-x", None), [], n.fixes)
        return n, pr, reason, tries[0]

    def test_ci_a_not_mergeable_refusal_rebases_then_merges(self):
        n, _, reason, tries = self.to_merged_with_ci(refusals=1)
        self.assertIsNone(reason)
        self.assertEqual(tries, 2)
        self.assertEqual(
            n.flow.merging.rebase.call_count, 2
        )  # the first push's, then the conflict's
        self.assertEqual(n.fixes.budget.attempt("rebase"), "1/2")

    def test_ci_a_refusal_that_keeps_coming_stops_with_the_rebase_budget(self):
        _, pr, reason, tries = self.to_merged_with_ci(refusals=99)
        self.assertEqual(reason.kind, "rebase")
        self.assertIn(f"{pr} still conflicts with night/2026-12-06 after 2 tries", reason)
        self.assertEqual(tries, 3)

    def gaps_after(self, n):
        """The report's gaps for a night whose only ticket #1 merged after the notes `n` made."""

        def log(at):
            for i, c in enumerate(n.say.note.call_args_list):
                at(f"22:00:{i:02d}").note(c.args[0], c.kwargs.get("kind"))

        state = night_state(
            {"_night": {"pid": 0}, "1": {"title": "t", "status": "merged", "pr": self.PR}}, log
        )
        return nf.gaps(nf.read_night(state))

    def test_a_refusal_the_rebase_handled_is_no_unmerged_gap(self):
        # #227: the conflict's own lines say what happened; "refused a green PR" isn't true
        n, _, reason, _ = self.to_merged_with_ci(refusals=1)
        self.assertIsNone(reason)
        self.assertNotIn("unmerged", self.gaps_after(n))


class StaleDirtyAfterMove(unittest.TestCase):
    """The 0.11.0 smoke night: CI red, the CI fix, then the rebase before its push moved the
    branch onto a night branch another ticket had moved. GitHub still said DIRTY on the first
    look after that push, though the PR was mergeable."""

    PR = "https://github.com/o/r/pull/7"
    RED = nf.ci_wait.Red([{"name": "test", "link": "x/runs/5/job/1"}])

    def to_merged(self, dirty_for):
        """The second push's PR says DIRTY for `dirty_for` seconds after the push, then is
        green; return (the night, the reason it stopped or None)."""
        t, sha, pushed, merged = [0.0], ["built"], [], []

        def view(args):
            dirty = t[0] - pushed[-1] < dirty_for
            return {
                "state": "MERGED" if merged else "OPEN",
                "mergeStateStatus": "DIRTY" if dirty else "BLOCKED",
                "headRefOid": sha[0],
                "statusCheckRollup": [GREEN],
            }

        github = FakeGitHub({"pr create": self.PR, "pr merge": merged.append, "pr view": view})
        n = fix_night(
            state=Path(tempfile.mkdtemp()), github=github, maxFixTries=1, requiredChecks=["test"]
        )
        n.say.note = mock.Mock()
        rebases = []  # the first and any later go through as is

        def rebase(ticket, tests, fixes):  # the second, after the fix, conflicts: its agent
            rebases.append(ticket)  # takes a rebase try and moves the branch onto the night's
            if len(rebases) == 2:
                fixes.budget.take("rebase")
                sha[0] = "rebased"

        n.flow.merging.rebase = mock.Mock(side_effect=rebase)
        n.flow.merging.fix_ci = mock.Mock(side_effect=lambda *a, **k: sha.__setitem__(0, "fixed"))
        real, waits = n.flow.merging.wait, []

        def wait(*a, **k):  # the first wait is red; the one after the fix is the real wait
            waits.append(a)
            return self.RED if len(waits) == 1 else real(*a, **k)

        n.flow.merging.wait = mock.Mock(side_effect=wait)

        def run(*cmd, cwd=None):
            if "push" in cmd:
                pushed.append(t[0])
            if "ls-remote" in cmd:
                return ""
            return sha[0]

        with (
            mock.patch.object(nf.process, "run", run),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.worktrees, "close_worktree", lambda *a: None),
            mock.patch.object(nf.process, "clock", lambda: t[0]),
            mock.patch.object(nf.process, "pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            n.fixes = nf.TicketFixes.of(n.of.cfg)
            _, reason = merge(n, nf.Ticket(1, Path("."), "ticket/1-x", None), [], n.fixes)
        return n, reason

    def test_a_stale_dirty_after_a_rebase_that_moved_the_branch_still_merges(self):
        n, reason = self.to_merged(dirty_for=1)
        self.assertIsNone(reason)
        self.assertEqual(n.fixes.budget.attempt("rebase"), "1/1")  # no rebase try taken

    def test_a_conflict_github_keeps_reporting_still_ends_after_the_rebase_tries(self):
        # #178's guard stays: DIRTY on every look is a conflict, within the rebase budget
        _, reason = self.to_merged(dirty_for=10**6)
        self.assertEqual(reason.kind, "rebase")
        self.assertIn(f"{self.PR} still conflicts with night/2026-12-06 after 1 tries", reason)


def master_queue_night(answers=()):
    """A queue_night of ticket #1 on a repo whose default branch is master: its GitHub answers
    `answers` too, and it reads what already fails there, as a real night does."""
    n = queue_night([1], default="master")
    n.github.answers.update(answers)
    del n.opener.known_failures  # queue_night's no-op: the real one runs
    return n


class MergedBranchGoes(unittest.TestCase):
    """#385: a merged PR's branch is deleted on GitHub (a real origin here), so a partial or
    reopened ticket is a candidate again the next night, and the review fix's branch goes too."""

    def setUp(self):
        branches = ("main", "ticket/5-x", "review-fix/2026-12-06-010203")
        root, _, self.top = cloned(self, {"app.js": "x = 1\n"}, push=branches, name="app")
        self.n = fix_night(state=root / "state", results={}, github=FakeGitHub())

    def merged(self, n, branch):
        self.n.ticket_branch.merged(nf.Ticket(n, self.top.parent / "wt" / str(n), branch, None))

    def on_github(self):
        return git("ls-remote", "--heads", "origin", cwd=self.top)

    def test_a_merged_tickets_branch_goes_and_the_ticket_is_ready_again(self):
        self.merged(5, "ticket/5-x")
        self.assertNotIn("ticket/5-x", self.on_github())
        self.n.github.answers["issue view 5"] = issue_json(5)
        (c,) = self.n.queue.candidates([5])
        self.assertIsNone(nf.not_ready(c, {}, "night-flow:tonight"))

    def test_the_review_fixs_branch_goes_too(self):
        self.merged("night", "review-fix/2026-12-06-010203")
        self.assertNotIn("review-fix/", self.on_github())

    def test_a_branch_github_already_deleted_is_no_matter(self):
        git("push", "-q", "origin", "--delete", "ticket/5-x", cwd=self.top)
        self.merged(5, "ticket/5-x")  # the repo deletes head branches itself: no error
        self.assertIn("refs/heads/main", self.on_github())

    def test_a_delete_github_refuses_is_logged_with_what_it_holds_back(self):
        # #484 L9: a leftover branch keeps its ticket not ready, so the log says so
        hook = self.top.parent / "origin" / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho 'error: deletes refused' >&2\nexit 1\n")
        hook.chmod(0o755)
        logged = []
        self.n.github.log = logged.append
        self.merged(5, "ticket/5-x")
        self.assertIn("ticket/5-x", self.on_github())
        (line,) = logged
        self.assertIn("ticket/5-x", line)
        self.assertIn("pre-receive hook declined", line)
        self.assertIn("not ready", line)


class DefaultBranch(unittest.TestCase):
    """#112: a repo whose default branch isn't `main`; its tests don't run here (#262)."""

    def setUp(self):
        _, self.origin, self.top = cloned(
            self, {"app.js": "x = 1\n"}, push=("master",), default="master", name="app"
        )

    def night(self, github=None, **cfg):
        github = github or FakeGitHub(
            {"issue list": [{"number": 1, "title": "t", "body": "b", "labels": []}]}
        )
        n = fix_night(repo="o/app", default="master", github=github, **cfg)
        n.warned = []
        n.say.warn = lambda line, *a, **k: n.warned.append(line)
        return n

    def test_a_master_repo_runs_a_night(self):
        n = self.night()
        snap = n.opener.open()
        self.assertEqual(snap["tickets"], [1])
        start = git("rev-parse", "origin/master", cwd=self.top)
        self.assertEqual(git("rev-parse", "origin/night/2026-12-06", cwd=self.top), start)
        self.assertEqual(git("rev-parse", "night-start-2026-12-06", cwd=self.top), start)

    def test_a_ticket_assigned_to_someone_else_is_not_warned_again_when_the_night_opens(self):
        # #205: the preflight warns about it, once
        n = self.night(
            FakeGitHub(
                {
                    "api user": "me",
                    "issue list": [
                        {
                            "number": 1,
                            "title": "t",
                            "body": "b",
                            "labels": [],
                            "assignees": [{"login": "x"}],
                        }
                    ],
                }
            )
        )
        n.opener.open()
        self.assertEqual(n.warned, [])

    def test_no_test_command_runs_before_the_first_ticket(self):
        # #262: the default branch's tests no longer run here; CI's last run says what fails
        (self.top / "package.json").write_text('{"scripts": {"test": "exit 1"}}')
        n = master_queue_night()
        ran = []
        with (
            mock.patch.object(nf.process, "run_command", lambda *a, **k: ran.append(a) or (0, "")),
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(n.tickets.data["1"]["status"], "merged")
        self.assertEqual(ran, [])
        self.assertFalse((n.folder.path / "already-failing.md").exists())

    def known_night(self, runs, jobs):
        """A night (#254) whose GitHub answers `gh run list` with `runs` and each `gh run view`
        with `jobs`; return its folder once it ran."""
        n = master_queue_night({"run view": {"jobs": jobs}, "run list": runs})
        ran = []
        with (
            mock.patch.object(nf.process, "run_command", lambda *a, **k: ran.append(a) or (0, "")),
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(ran, [])  # no test command runs on the laptop for this
        return n

    def prompts(self, state):
        """Every agent prompt of a ticket (tests, build, review, fix) and the night's review and
        its fix, with the night's folder `state`."""
        n = build(reviews=(["a.js:1 (spec): x"], []), state=state)
        r = ReviewFix()
        failing = state / "already-failing.md"
        review = r.review(
            list(r.FINDINGS),
            fix_review=False,
            failing=failing.read_text() if failing.exists() else None,
        )
        return [c.prompt for c in n.agent_runs.launch.calls] + review.prompts

    RED_RUN = (
        {"databaseId": 41, "headSha": "abc1234def", "status": "completed", "conclusion": "failure"},
    )
    RED_JOBS = (
        {"name": "lint", "conclusion": "success"},
        {"name": "e2e (chromium)", "conclusion": "failure"},
    )

    def test_a_check_that_failed_on_the_default_branch_is_named_once_in_every_prompt(self):
        n = self.known_night(self.RED_RUN, self.RED_JOBS)
        self.assertTrue(any(c[:2] == ("run", "list") and "master" in c for c in n.github.calls))
        prompts = self.prompts(n.folder.path)
        self.assertEqual(len(prompts), 7)
        for prompt in prompts:
            self.assertEqual(prompt.count("e2e (chromium)"), 1, prompt)
            self.assertNotIn("lint", prompt.split(nf.NIGHT_RULES)[-1], prompt)

    def test_a_commit_status_red_on_the_default_branch_is_recorded_too(self):
        # #322, #298's case: CircleCI's status is no Actions job, yet red before the night
        green = [
            {
                "databaseId": 42,
                "headSha": "abc1234def",
                "status": "completed",
                "conclusion": "success",
            }
        ]
        n = master_queue_night(
            {
                "run list": green,
                "run view": {"jobs": [{"name": "test", "conclusion": "success"}]},
                "api repos/o/r/commits/master/status": {
                    "statuses": [
                        {"context": "ci/circleci", "state": "failure"},
                        {"context": "codecov", "state": "success"},
                        {"context": "vercel", "state": "pending"},
                    ]
                },
            }
        )
        n.opener.known_failures()
        self.assertEqual(n.folder.read_failing_checks(), {"ci/circleci"})
        self.assertIn("- ci/circleci: failure", n.folder.read_failing_note())

    def test_a_green_last_run_lists_nothing(self):
        green = [
            {
                "databaseId": 42,
                "headSha": "abc1234def",
                "status": "completed",
                "conclusion": "success",
            }
        ]
        n = self.known_night(green, [{"name": "e2e (chromium)", "conclusion": "success"}])
        self.assertFalse((n.folder.path / "already-failing.md").exists())
        for prompt in self.prompts(n.folder.path):
            self.assertTrue(prompt.endswith(nf.NIGHT_RULES), prompt)

    def test_every_agent_and_review_is_told_those_failures_are_not_theirs(self):
        skills = PLUGIN / "skills"
        # every agent's prompt carries the rule (#208); each review says what it means there
        self.assertIn(".night-flow/already-failing.md", nf.NIGHT_RULES)
        self.assertIn("don't count them as findings", nf.NIGHT_RULES)
        for name in ("ticket-review", "review"):
            text = (skills / name / "SKILL.md").read_text()
            self.assertIn("unless it already failed before tonight", text, name)


if __name__ == "__main__":
    unittest.main()
