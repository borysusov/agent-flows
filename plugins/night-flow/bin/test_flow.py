"""A ticket's flow: its steps, its PR, its CI wait and merge; and the night's review and fix."""

import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fakes import (
    OLD_TEST,
    FakeGitHub,
    bare,
    bare_night,
    commit,
    fix_night,
    gaps_of,
    git,
    identity,
    in_turn,
    nf,
    night_state,
    patch_all,
    pr_ticket,
    queue_night,
    stopped_on,
)

HERE = Path(__file__).resolve().parent


def build(
    reviews=((),),
    ship=("https://pr/1", None),
    dirty="",
    labels=(),
    claude=None,
    files=(),
    state=None,
    empty=(),
    **cfg,
):
    """build_ticket(#1) with fake agents and git: each ticket review answers the next of
    `reviews` (its findings), every other agent run is `claude` (else a plain done);
    `dirty` is what `git status` shows once a review ran; `files` (name: text) are in the
    worktree, over a ticket file with one criterion a test can check; `empty` the kinds of
    agent run that commit nothing (every other commits one test file); `state` is the night's
    folder (else a new one)."""
    n = fix_night(**cfg)
    n.state = state or Path(tempfile.mkdtemp())
    n.lock, n.results, n.stops = threading.Lock(), {}, []
    n.lines = []
    n.log = lambda msg, *a, **k: n.lines.append(msg)

    def write_ticket(num, wt):
        (wt / ".night-flow").mkdir(parents=True)
        for name, text in {nf.handoff("ticket"): TESTABLE_TICKET, **dict(files)}.items():
            (wt / name).write_text(text)

    n.files.write_ticket = write_ticket
    answers = iter(reviews)
    n.findings_seen = []  # review-findings.md, as each fix agent saw it

    def agent(num, wt, prompt, kind, schema=None, cfg=None):
        n.last_run = kind
        if not kind.endswith("review"):
            f = wt / nf.handoff("review-findings")
            n.findings_seen.append(f.read_text() if f.exists() else None)
            if claude:
                return claude(num, wt, prompt, kind, schema=schema, cfg=cfg)
            return {"status": "done", "message": "ok"}
        n.reviewed_once = True
        return {"status": "done", "message": "# Review", "findings": list(next(answers))}

    n.runner.claude = mock.Mock(side_effect=agent)
    n.runner.run_step = mock.Mock(wraps=n.runner.run_step)
    n.flow.ship = mock.Mock(return_value=ship)
    n.runner.broken = mock.Mock(return_value="")
    n.git = []
    n.github = FakeGitHub()  # its calls: every gh call the ticket made
    with (
        patch_all("run", build_git(n, dirty, empty)),
        patch_all("try_run", mock.Mock()),
        patch_all("added_lines", lambda wt, since: dict(PROTECTED)),
    ):
        n.flow.ticket({"number": 1, "title": "Sum", "labels": list(labels)})
    n.steps_run = n.runner.run_step.call_args_list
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
        return "abc"

    return fake_run


TESTABLE_TICKET = "# #1 Sum\n\n## Acceptance criteria\n\n- [ ] `sum(1, 2)` returns 3\n"


def agent_runs(n):
    return [(bare(c.args[2]), c.args[3]) for c in n.runner.claude.call_args_list]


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


class ClosingComment(unittest.TestCase):
    def test_a_merged_ticket_s_close_comment_is_signed(self):
        n = build()
        (close,) = n.github.sent("issue close")
        self.assertIn("night-flow", close[4])
        self.assertEqual(close[4].splitlines()[-1], nf.ATTRIBUTION)  # signed
        self.assertTrue(close[4].startswith("Merged into night/2026-12-06 by https://pr/1."))


class CiWaitOnTheBoard(unittest.TestCase):
    def test_the_pr_wait_says_ci_running_then_green_and_not_merged(self):
        n = fix_night(requiredChecks=["test"])
        n.view.thread.key = 3
        t, seen = [0.0], []
        pending = {**GREEN, "status": "IN_PROGRESS", "conclusion": None}
        polls = iter([[pending], [pending], [GREEN], [GREEN], "MERGED"])

        def view(args):
            rollup = next(polls)
            state = "MERGED" if rollup == "MERGED" else "OPEN"
            return {
                "state": state,
                "mergeStateStatus": "BLOCKED",
                "headRefOid": "abc",
                "statusCheckRollup": rollup,
            }

        def pause(seconds):
            t[0] += seconds
            seen.extend(n.view.lines([]))

        n.github = FakeGitHub({"pr view": view})
        with (
            patch_all("clock", lambda: t[0]),
            patch_all("pause", pause),
            patch_all("POLL", 30),
        ):
            self.assertEqual(
                n.flow.wait(pr_ticket("https://github.com/o/r/pull/9")), ("merged", None)
            )
        self.assertEqual(
            seen,
            [
                "#3 waiting for CI on PR 9 (30 s)",
                "#3 waiting for CI on PR 9 (1 min)",
                "#3 merging PR 9 (30 s)",
                "#3 merging PR 9 (1 min)",
            ],
        )


class OnePrPoll(unittest.TestCase):
    def test_one_call_per_pr_poll(self):
        n = fix_night(requiredChecks=["test"])
        green = {
            "__typename": "CheckRun",
            "name": "test",
            "status": "COMPLETED",
            "conclusion": "SUCCESS",
        }
        views = [
            {"state": "OPEN", "mergeStateStatus": "BLOCKED", "statusCheckRollup": []},
            {"state": "OPEN", "mergeStateStatus": "BLOCKED", "statusCheckRollup": [green]},
            {"state": "MERGED", "mergeStateStatus": "UNKNOWN", "statusCheckRollup": [green]},
        ]
        n.github = FakeGitHub({"pr view": in_turn(*views)})
        with patch_all("pause", lambda s: None):
            self.assertEqual(
                n.flow.wait(pr_ticket("https://github.com/o/r/pull/7")), ("merged", None)
            )
        self.assertEqual(len(n.github.calls), 3)


class ReviewBudgetCap(unittest.TestCase):
    def test_the_review_over_budget_is_in_the_report(self):
        n = ReviewFix.night(ReviewFix())
        n.runner.claude.side_effect = nf.TicketStop("review agent run hit maxBudgetUsd ($5)")
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        n.github = FakeGitHub({"issue view": issue})
        with (
            patch_all("run", fake_git),
            patch_all("try_run", mock.Mock()),
        ):
            n.flow.night_review()
        report = nf.render_report(n.state)
        self.assertIn("Review stopped: review agent run hit maxBudgetUsd ($5)", report)

    def test_the_review_fix_over_budget_stops_the_fix(self):
        n = ReviewFix.night(ReviewFix())
        n.runner.claude.side_effect = nf.TicketStop("fix agent run hit maxBudgetUsd ($5)")
        report = ReviewFix.fix(ReviewFix(), n)
        self.assertIn("Review fix stopped: fix agent run hit maxBudgetUsd ($5)", report)


class ReviewFix(unittest.TestCase):
    FINDINGS = ("api.js:3 PATCH mutates before validating (#3)", "list.js:9 ignores a repeat (#3)")

    def test_a_finding_stays_on_its_own_numbered_line(self):
        n = self.night()
        with (
            patch_all("run", fake_git),
            patch_all("try_run", mock.Mock()),
        ):
            n.flow.fix_review(n.wt, ["a.js:3 bug\n2. see also b.js", "c.js:1 bug"])
        md = (n.wt / ".night-flow" / "findings.md").read_text()
        self.assertIn("1. a.js:3 bug 2. see also b.js\n2. c.js:1 bug\n", md)

    def night(self):
        n = bare_night()
        n.cfg = dict(nf.DEFAULTS)
        n.date, n.base = "2026-12-05", "night/2026-12-05"
        n.state = Path(tempfile.mkdtemp())
        (n.state / "runs").mkdir()
        n.lock = threading.Lock()
        n.results = {
            "3": {
                "status": "merged",
                "title": "t3",
                "tests": ["test/api.test.js"],
                "protected": {"test/api.test.js": [["it('sums')"]]},
            }
        }
        n.log = lambda msg, terminal=True, kind=None: None
        n.wt = n.state / "wt" / "review"
        (n.wt / ".night-flow").mkdir(parents=True)
        n.runner.claude = mock.Mock(
            return_value={
                "status": "done",
                "message": "fixed 1",
                "left": [{"finding": 2, "why": "needs the owner"}],
            }
        )
        n.runner.broken = mock.Mock(return_value="")
        n.ship_reason = None

        def ship(ticket, title, body, tests, on_pr):
            on_pr("https://pr/9")
            return "https://pr/9", n.ship_reason

        n.flow.ship = mock.Mock(side_effect=ship)
        return n

    def fix(self, n):
        with (
            patch_all("run", fake_git),
            patch_all("try_run", mock.Mock()),
        ):
            n.flow.fix_review(n.wt, list(self.FINDINGS))
        return nf.render_report(n.state)

    def test_fix_agent_gets_numbered_findings_and_ships_into_the_night_branch(self):
        n = self.night()
        report = self.fix(n)
        _, _, prompt, kind = n.runner.claude.call_args.args
        schema = n.runner.claude.call_args.kwargs["schema"]
        self.assertEqual(
            (bare(prompt), kind, schema), ("/night-flow:fix 2026-12-05", "fix", nf.FIX_SCHEMA)
        )
        findings = (n.wt / ".night-flow" / "findings.md").read_text()
        self.assertIn(f"1. {self.FINDINGS[0]}\n2. {self.FINDINGS[1]}\n", findings)
        args = n.flow.ship.call_args.args
        self.assertTrue(args[0].branch.startswith("review-fix/2026-12-05"))
        # its tests from before the night are those at the night's start tag (#321)
        self.assertEqual(args[0].start, "night-start-2026-12-05")
        # the test writers' lines of tonight's tickets stay guarded
        self.assertEqual(args[3], {"test/api.test.js": [["it('sums')"]]})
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
        body = n.flow.ship.call_args.args[2]
        self.assertTrue(body.startswith("## Summary\n\n1 of 2 review findings fixed, 1 left."))

    def assert_all_left(self, report, reason):
        self.assertIn(reason, report)
        self.assertIn("1. left", report)
        self.assertIn("2. left", report)
        self.assertNotIn("fixed —", report)

    def test_changed_acceptance_test_is_not_shipped_and_named(self):
        n = self.night()
        n.runner.broken.return_value = "test/api.test.js (lines the test writer wrote were changed)"
        report = self.fix(n)
        n.flow.ship.assert_not_called()
        self.assert_all_left(report, "test/api.test.js")

    def test_a_blocked_agent_or_no_commits_is_not_shipped(self):
        for setup, reason in (
            (
                lambda n: setattr(
                    n.runner.claude, "return_value", {"status": "blocked", "message": "no"}
                ),
                "blocked",
            ),
        ):
            n = self.night()
            setup(n)
            report = self.fix(n)
            n.flow.ship.assert_not_called()
            self.assert_all_left(report, reason)
        n = self.night()
        with (
            patch_all("run", lambda *c, cwd=None: "0" if "rev-list" in c else "x"),
            patch_all("try_run", mock.Mock()),
        ):
            n.flow.fix_review(n.wt, list(self.FINDINGS))
        n.flow.ship.assert_not_called()
        self.assert_all_left(nf.render_report(n.state), "said done but made no commits")

    def test_pr_not_merged_leaves_every_finding(self):
        n = self.night()
        n.ship_reason = "CI still red after a fix attempt (test)"
        self.assert_all_left(self.fix(n), "CI still red")

    def test_a_crash_is_reported_not_raised(self):
        n = self.night()
        n.runner.claude.side_effect = RuntimeError("claude -p exit 1")
        self.assert_all_left(self.fix(n), "claude -p exit 1")

    def review(self, findings, setup_code=None, fix_review=True, failing=None, covered=(), **cfg):
        """Run review(); `setup_code` is the exit code of the config's `setup`, if it has one;
        `failing` is the night's already-failing.md, if it has one; `covered` is what the
        review marks covered or fixed."""
        n = self.night()
        if failing is not None:
            (n.state / "already-failing.md").write_text(failing)
        n.cfg.update(cfg, **({"setup": "npm ci"} if setup_code is not None else {}))
        review = {
            "status": "done",
            "message": "# Review",
            "findings": findings,
            "covered": list(covered),
        }
        fixed = {"status": "done", "message": "fixed", "left": []}
        n.events = []  # the setup command and the agent runs, in order
        n.prompts = []  # each agent's whole prompt

        def agent(num, wt, prompt, *a, **k):
            n.events.append(("agent", bare(prompt), wt))
            n.prompts.append(prompt)
            failed = wt / nf.handoff(
                "setup-failed"
            )  # what the agent reads: the worktree goes at the end
            n.setup_failed = failed.read_text() if failed.exists() else None
            return fixed if prompt.startswith("/night-flow:fix") else review

        n.runner.claude.side_effect = agent
        if fix_review:
            n.flow.fix_review = mock.Mock()

        def run_command(cmd, cwd, env=None, limit=None, stopping=None):
            if cmd == "npm ci":
                n.events.append(("setup", cwd))
                return setup_code, "npm ERR! 404"
            return 0, ""

        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        with (
            patch_all("run", fake_git),
            patch_all("try_run", mock.Mock(return_value=mock.Mock(returncode=0))),
            patch_all("run_command", run_command),
        ):
            n.github = FakeGitHub({"issue view": issue})
            n.flow.night_review()
        self.assertEqual(n.runner.claude.call_args_list[0].kwargs["schema"], nf.NIGHT_REVIEW_SCHEMA)
        return n

    def test_a_covered_item_shows_its_proof_in_the_report(self):
        # #260: each item the review marks covered or fixed names the file and line showing it
        proof = {"what": "config.js reads the stricter schema", "proof": "config.js:42"}
        n = self.review([], covered=[proof])
        n.flow.fix_review.assert_not_called()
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
        n.flow.fix_review.assert_called_once_with(n.wt, [*self.FINDINGS, open_one], None)
        self.assertIn(
            "- data.js reads the stricter schema: open, no file and line shows it",
            nf.render_report(n.state),
        )

    def test_the_night_review_skill_asks_the_proof_line_of_each_covered_item(self):
        text = (HERE.parent / "skills" / "review" / "SKILL.md").read_text()
        self.assertIn(
            "`covered`: each reader you marked covered and each finding you call fixed", text
        )
        self.assertIn("`proof`, the `file:line` you read that shows it handled", text)
        self.assertIn("the script reports the item as an open finding", text)

    def test_findings_start_one_fix_agent(self):
        n = self.review(list(self.FINDINGS))
        n.flow.fix_review.assert_called_once_with(n.wt, list(self.FINDINGS), None)

    def test_the_review_runs_setup_in_its_worktree_before_the_agent(self):
        n = self.review([], setup_code=0)
        self.assertEqual(
            n.events, [("setup", n.wt), ("agent", "/night-flow:review 2026-12-05", n.wt)]
        )
        self.assertIsNone(n.setup_failed)
        self.assertEqual((n.state / "review.md").read_text(), "# Review")

    def test_a_failed_setup_reviews_by_reading_and_says_so(self):
        n = self.review([], setup_code=1)
        self.assertEqual([e[0] for e in n.events], ["setup", "agent"])
        self.assertIn("npm ERR! 404", n.setup_failed)  # the agent knows
        review = (n.state / "review.md").read_text()
        self.assertTrue(review.startswith("The review read the code without running the tests"))
        self.assertIn("npm ERR! 404", review)
        self.assertIn("# Review", review)

    def test_a_failed_setup_stops_the_fix_before_its_agent(self):
        n = self.review(list(self.FINDINGS), setup_code=1, fix_review=False)
        self.assertEqual([e[0] for e in n.events], ["setup", "agent"])  # the review, no fix agent
        n.flow.ship.assert_not_called()
        self.assert_all_left(nf.render_report(n.state), "setup failed")

    def test_review_on_a_fresh_clone_keeps_the_night_folder_out_of_git(self):
        exclude = GIT_DIR / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("# git ls-files --others --exclude-from=.git/info/exclude\n")
        self.review([])
        self.review([])  # a second review adds no second line
        self.assertEqual(exclude.read_text().splitlines().count(".night-flow/"), 1)

    def test_a_stopped_review_still_says_setup_failed(self):
        n = self.night()
        n.cfg["setup"] = "npm ci"
        n.runner.claude.side_effect = nf.TicketStop("review agent run hit maxBudgetUsd ($5)")
        issue = {"number": 3, "title": "t3", "body": "", "comments": [], "parent": None}
        with (
            patch_all("run", fake_git),
            patch_all("try_run", mock.Mock()),
            patch_all("run_command", lambda *a, **k: (1, "npm ERR! 404")),
        ):
            n.github = FakeGitHub({"issue view": issue})
            n.flow.night_review()
        review = (n.state / "review.md").read_text()
        self.assertTrue(review.startswith("The review read the code without running the tests"))
        self.assertIn("Review stopped: review agent run hit maxBudgetUsd", review)

    def test_setup_runs_once_for_the_review_and_its_fix(self):
        n = self.review(list(self.FINDINGS), setup_code=0, fix_review=False)
        self.assertEqual([e[0] for e in n.events], ["setup", "agent", "agent"])
        self.assertEqual(n.events[2][1], "/night-flow:fix 2026-12-05")

    def test_no_findings_no_fix_agent(self):
        self.review([]).flow.fix_review.assert_not_called()

    def test_nothing_protected_is_nothing_broken(self):
        n = bare_night()
        with patch_all("try_run", mock.Mock()) as try_run:
            self.assertEqual(n.runner.broken(Path("."), "abc", {}), "")
        try_run.assert_not_called()


class TestWriterExtends(unittest.TestCase):
    """#253: a fake night in a real repo where the test writer extends an existing test
    instead of adding a near-copy. The ticket goes on, its PR lists the test under "Changed
    existing tests", and the guard protects only the lines the test writer wrote."""

    FILE = "test/app.test.js"
    EXTRA = "  expect(size(big)).toBeLessThan(500)\n"

    def setUp(self):
        identity(self)
        root = Path(tempfile.mkdtemp())
        origin, self.top = root / "origin", root / "top"
        git("init", "-q", "--bare", "-b", "main", str(origin), cwd=root)
        git("clone", "-q", str(origin), str(self.top), cwd=root)
        commit(self.top, {"app.js": "x = 1\n", self.FILE: OLD_TEST}, "base")
        git("push", "-q", "origin", "HEAD:refs/heads/night/2026-12-06", cwd=self.top)
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        nf.exclude_night_folder()  # as the night's start does

    def night(self, claude):
        n = fix_night()
        n.state = self.top.parent / "state"
        n.state.mkdir()
        n.results, n.stops, n.warn = {}, [], lambda *a, **k: None

        def write_ticket(num, wt):
            (wt / ".night-flow").mkdir()
            (wt / nf.handoff("ticket")).write_text(TESTABLE_TICKET)

        n.files.write_ticket = write_ticket
        n.runner.claude = mock.Mock(side_effect=claude)
        n.flow.ship = mock.Mock(return_value=("https://pr/1", None))
        n.github = FakeGitHub()
        n.flow.ticket({"number": 1, "title": "Size cap", "labels": []})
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
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertEqual(n.results["1"]["kind"], "tests-changed")
        self.assertEqual(
            n.results["1"]["reason"], "the test writer committed files that aren't tests: sum.js"
        )
        self.assertEqual([c.args[3] for c in n.runner.claude.call_args_list], ["tests"])

    def test_an_extended_existing_test_is_listed_and_the_ticket_goes_on(self):
        n = self.night(self.extend)
        self.assertNotEqual(n.results["1"].get("status"), "stopped", n.results["1"])
        body = n.flow.ship.call_args.args[2]
        self.assertIn(f"Changed existing tests: {self.FILE}", body)
        self.assertIn(self.FILE, n.results["1"]["changedTests"])
        # only the test writer's own line is guarded, not the older test around it
        self.assertEqual(n.flow.ship.call_args.args[3], {self.FILE: [[self.EXTRA.rstrip("\n")]]})

    def test_the_test_writer_skill_says_to_extend_an_existing_test(self):
        text = (HERE.parent / "skills" / "tests" / "SKILL.md").read_text()
        self.assertIn("extend that test", text)
        self.assertIn("Changed existing tests", text)
        self.assertNotIn("change, skip or delete an existing test", text)


class CiTries(unittest.TestCase):
    def ship(self, results, **cfg):
        n = fix_night(**cfg)
        n.flow.rebase = mock.Mock(return_value=None)
        n.flow.wait = mock.Mock(side_effect=results)
        n.flow.fix_ci = mock.Mock(return_value=None)
        n.state = Path(tempfile.mkdtemp())  # its wt/: "." below is not in it, so nothing goes
        n.github = FakeGitHub({"pr create": "https://pr/1"})
        with (
            patch_all("run", lambda *c, cwd=None: "https://pr/1"),
            patch_all("try_run", mock.Mock()),
        ):
            _, reason = n.flow.ship(
                nf.Ticket(1, Path("."), "ticket/1-x", None),
                "t",
                "b",
                {"t.js": [["x"]]},
                lambda pr: None,
            )
        return n, reason

    RED = ("red", [{"name": "test", "link": "x/runs/5/job/1"}])

    def test_red_ci_gets_max_fix_tries_then_stops(self):
        n, reason = self.ship([self.RED] * 3, maxFixTries=2)
        self.assertEqual(n.flow.fix_ci.call_count, 2)
        self.assertIn("2 fix tries", reason)

    def test_a_later_try_can_turn_ci_green(self):
        n, reason = self.ship([self.RED, self.RED, ("merged", None)], maxFixTries=2)
        self.assertIsNone(reason)
        self.assertEqual(n.flow.fix_ci.call_count, 2)

    def test_max_fix_tries_must_be_a_whole_number(self):
        for bad in (-1, "2", 1.5, None, True):
            self.assertIsNotNone(nf.config_error({**nf.DEFAULTS, "maxFixTries": bad}), bad)
        self.assertIsNone(nf.config_error({**nf.DEFAULTS, "maxFixTries": 0}))


class TestWriterSwitch(unittest.TestCase):
    def build(self, ship=("https://pr/1", None), labels=(), claude=None, **cfg):
        return build(ship=ship, labels=labels, claude=claude, **cfg)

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
        self.assertEqual(n.flow.ship.call_args.args[3], PROTECTED)
        self.assertFalse((n.state / "wt" / "1" / ".night-flow" / "no-test-writer.md").exists())
        # no pr.md: the body carries the implementer's done summary
        self.assertEqual(
            n.flow.ship.call_args.args[2],
            "Closes #1\n\nok\n\nOpened by night-flow for night/2026-12-06.",
        )

    def test_the_body_is_the_implementers_pr_md(self):
        def implementer(num, wt, prompt, kind, **kw):
            if kind == "build":
                (wt / ".night-flow" / "pr.md").write_text("## Summary\n\nAdds sum.\n")
            return {"status": "done", "message": "ok"}

        n = self.build(claude=implementer)
        self.assertEqual(
            n.flow.ship.call_args.args[2],
            "Closes #1\n\n## Summary\n\nAdds sum.\n\nOpened by night-flow for night/2026-12-06.",
        )

    def test_a_ticket_review_fix_s_updated_pr_md_is_the_published_body(self):
        # #250: the fix agent rewrites the body handoff when its fix changes what it says
        def agent(num, wt, prompt, kind, **kw):
            pr = wt / nf.handoff("pr")
            if kind == "build":
                pr.write_text("## Summary\n\nAdds sum, off by one.\n")
            elif kind == "fix" and nf.handoff("pr") in prompt:
                pr.write_text("## Summary\n\nAdds sum.\n")
            return {"status": "done", "message": "ok"}

        n = build(reviews=(["sum.js:3 (spec): off by one"], []), claude=agent)
        self.assertEqual(
            n.flow.ship.call_args.args[2],
            "Closes #1\n\n## Summary\n\nAdds sum.\n\nOpened by night-flow for night/2026-12-06.",
        )

    def test_the_test_writer_always_runs_and_the_night_records_no_switch(self):
        # #204: no `testWriter` setting; only the tests-off label skips it, per ticket
        self.assertNotIn("testWriter", nf.DEFAULTS)
        n = queue_night([])
        n.run()
        results = json.loads((n.state / "results.json").read_text())
        self.assertNotIn("testWriter", results["_night"])
        self.assertNotIn("Test writer:", nf.render_report(n.state))


class PartialTicket(unittest.TestCase):
    """#251: the build agent marks a ticket partial; its PR closes nothing, its issue stays
    open after the merge, and the report says why."""

    WHY = "only the parser; the CLI part is left"

    def partial(self, pr_md=None):
        def agent(num, wt, prompt, kind, **kw):
            if kind == "build" and pr_md:
                (wt / nf.handoff("pr")).write_text(pr_md)
            out = {"status": "done", "message": "Adds the parser."}
            return {**out, "partial": self.WHY} if kind == "build" else out

        return build(claude=agent)

    def test_a_partial_ticket_s_pr_closes_nothing_and_its_issue_stays_open(self):
        n = self.partial()
        body = n.flow.ship.call_args.args[2]
        self.assertTrue(body.startswith("Part of #1\n\n"), body)
        self.assertNotIn("Closes", body)
        self.assertEqual(n.github.sent("issue close"), [])

    def test_a_closing_keyword_in_the_agent_s_pr_md_is_not_kept(self):
        n = self.partial("## Summary\n\nFixes #1 in part. Resolves: #1.\n")
        body = n.flow.ship.call_args.args[2]
        for word in ("Fixes #1", "Resolves: #1", "Closes"):
            self.assertNotIn(word, body)
        self.assertIn("Part of #1 in part.", body)

    def test_the_build_agent_s_schema_offers_partial(self):
        n = self.partial()
        (call,) = [c for c in n.runner.claude.call_args_list if c.args[3] == "build"]
        self.assertIn("partial", call.kwargs["schema"]["properties"])
        self.assertNotIn("partial", call.kwargs["schema"]["required"])

    def test_the_report_lists_it_merged_but_still_open_with_the_reason(self):
        n = self.partial()
        report = nf.render_report(n.state)
        merged = report.split("## Merged (1)\n", 1)[1].split("\n", 1)[0]
        self.assertIn(f"issue still open: {self.WHY}", merged)

    def test_a_partial_ticket_merged_while_the_night_was_cut_off_stays_open(self):
        n = fix_night()
        n.state = Path(tempfile.mkdtemp())
        n.results, n.lock, n.stops = {}, threading.Lock(), []
        n.github = mock.Mock()
        n.github.json.return_value = {"state": "MERGED"}
        n.tickets.start(1, title="a", branch="ticket/1")
        n.record(1, pr="https://pr/1", partial=self.WHY)
        n.cleanup.retry_cut_off()
        closes = [c for c in n.github.quiet.call_args_list if c[0][:2] == ("issue", "close")]
        self.assertEqual(closes, [])
        self.assertEqual(n.results["1"]["status"], "merged")

    def test_the_ticket_skill_names_the_partial_field(self):
        text = (HERE.parent / "skills" / "ticket" / "SKILL.md").read_text()
        self.assertIn("`partial`", text)


class TicketStart(unittest.TestCase):
    """#321: every step of a ticket runs on a record whose start is the night branch, so a
    fix step tells the tests the ticket found from those it added."""

    def test_each_step_of_a_ticket_starts_from_the_night_branch(self):
        n = build(reviews=(["a.js:1 wrong"], []))
        steps = [c.args[0].RUN for c in n.steps_run]
        self.assertEqual(steps, ["tests", "build", "ticket-review", "fix", "ticket-review"])
        starts = {c.args[1].start for c in n.steps_run}
        self.assertEqual(starts, {f"origin/{n.base}"})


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
        n.runner.claude.assert_called()
        self.assertFalse([x for x in n.lines if re.search(r"\bport\b", x, re.I)], n.lines)
        self.assertEqual(n.results["1"]["status"], "merged")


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
        runs = n.runner.claude.call_args_list
        self.assertEqual(
            [c.args[3] for c in runs], ["tests", "build", "ticket-review", "fix", "ticket-review"]
        )
        self.assert_once([c.args[2] for c in runs])
        self.assertTrue(runs[1].args[2].startswith("/night-flow:ticket 1\n"))

    def test_the_night_review_and_its_fix_get_the_rules_once(self):
        r = ReviewFix()
        n = r.review(list(r.FINDINGS), fix_review=False)
        self.assertEqual(len(n.prompts), 2)  # the review and its fix
        self.assert_once(n.prompts)
        n = r.night()
        r.fix(n)
        self.assert_once([n.runner.claude.call_args.args[2]])

    REPO_RULES = "Follow the repo's checks and coding rules"

    def test_every_agent_s_prompt_says_which_repo_rules_apply_at_night_once(self):
        # #257: checks and coding rules apply; the repo's PR procedure is night-flow's job
        n = build(reviews=(["a.js:1 (spec): x"], []))
        r = ReviewFix()
        review = r.review(list(r.FINDINGS), fix_review=False)
        prompts = [c.args[2] for c in n.runner.claude.call_args_list] + review.prompts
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
        published = n.signed(n.flow.ship.call_args.args[2])  # as ship opens the PR (#119)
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
            text = (HERE.parent / "skills" / name / "SKILL.md").read_text()
            for repeated in ("followUps", "$TMPDIR", "already-failing.md", "Don't fetch issues"):
                self.assertNotIn(repeated, text, f"{name}: {repeated}")


class FastChecksOnly(unittest.TestCase):
    """#289: CI is the judge. Every night agent runs fast checks only; none is asked to run
    e2e or the full suite, and the test writer only writes its tests."""

    SKILLS = ("tests", "ticket", "fix", "review", "ticket-review", "morning", "ci-fix", "rebase")
    FULL = re.compile(r"full (test )?suite|run the suite|run (the )?e2e", re.I)

    def ship_prompts(self):
        """The CI-fix and rebase agents' prompts, as night-flow's ship step writes them."""
        n = fix_night()
        n.view = nf.View(live=False)
        n.view.thread = mock.Mock()
        n.runner.run_step = mock.Mock(return_value=nf.Outcome({"status": "done"}, None))
        n.github = mock.Mock()
        n.github.quiet = mock.Mock(return_value="")
        wt = Path(tempfile.mkdtemp())
        n.flow.fix_ci(
            nf.Ticket(1, wt, "ticket/1-x", None),
            [{"name": "e2e", "link": "x/runs/5/job/1"}],
            {},
            "1/2",
        )
        rebased = iter([1, 0, 0])  # the rebase conflicts, the abort, then HEAD is on the base

        def git(*args, **kw):
            return subprocess.CompletedProcess(args, next(rebased), "", "")

        with patch_all("run", mock.Mock(return_value="")), patch_all("try_run", git):
            self.assertIsNone(n.flow.rebase(nf.Ticket(1, wt, "ticket/1-x", None), {}))
        runs = n.runner.run_step.call_args_list
        self.assertEqual([c.args[0].RUN for c in runs], ["fix", "rebase"])
        briefs = [c.args[0].brief(c.args[1], **c.kwargs["facts"]) for c in runs]
        return [f"/night-flow:{b.skill} 1\n\n{b.line}" for b in briefs]

    def agent_texts(self):
        n = build(reviews=(["a.js:1 (spec): x"], []))
        r = ReviewFix()
        review = r.review(list(r.FINDINGS), fix_review=False)
        prompts = [c.args[2] for c in n.runner.claude.call_args_list] + review.prompts
        skills = [(HERE.parent / "skills" / s / "SKILL.md").read_text() for s in self.SKILLS]
        return prompts, prompts + self.ship_prompts() + skills

    def test_every_agent_prompt_carries_the_rule(self):
        rule = "Run fast checks only (lint, types, the unit tests for the files you touched)"
        self.assertIn(rule, nf.NIGHT_RULES)
        self.assertIn("CI runs e2e and the full suite", nf.NIGHT_RULES)
        prompts, _ = self.agent_texts()
        self.assertEqual(len(prompts), 7)  # tests, build, review, fix, review; night review, fix
        for prompt in prompts:
            self.assertEqual(prompt.count(rule), 1, prompt)

    def test_no_agent_is_asked_to_run_e2e_or_the_full_suite(self):
        _, texts = self.agent_texts()
        for text in texts:
            for sentence in re.split(r"(?<=[.;:])\s+", bare(text)):
                if self.FULL.search(sentence):
                    self.assertIn("CI run", sentence, sentence)  # only CI runs them

    def test_the_test_writer_only_writes_its_tests(self):
        text = (HERE.parent / "skills" / "tests" / "SKILL.md").read_text()
        self.assertIn("Don't run, fix or judge them", text)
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
        # #321: no-tests is never believed; the script skips the test writer itself
        n = self.build(BY_HAND_TICKET)
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertIn("not every acceptance criterion is marked by hand", n.results["1"]["reason"])
        self.assertNotIn("noTests", n.results["1"])

    def test_a_ticket_file_all_by_hand_skips_the_test_writer(self):
        # #321: the script sees it from the ticket file: no test writer run to wait for
        n = build(files={nf.handoff("ticket"): BY_HAND_TICKET})
        self.assertEqual(
            agent_runs(n),
            [("/night-flow:ticket 1", "build"), ("/night-flow:ticket-review 1", "ticket-review")],
        )
        note = (n.state / "wt" / "1" / nf.handoff("no-test-writer")).read_text()
        self.assertIn("Write no acceptance tests", note)
        self.assertEqual(n.flow.ship.call_args.args[3], {})  # no acceptance tests to guard
        self.assertEqual(n.results["1"]["status"], "merged")
        self.assertIs(n.results["1"]["noTests"], True)
        self.assertIn("#1 test writer skipped: every acceptance criterion is by hand", n.lines)
        self.assertIn(
            "no automated tests: criteria are by hand; the test writer was skipped",
            nf.render_report(n.state),
        )

    def test_no_tests_with_a_commit_stops_the_ticket(self):
        # what it committed would go to the build unguarded
        n = self.build(BY_HAND_TICKET, empty=())
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertEqual(n.results["1"]["kind"], "tests-changed")
        self.assertIn("the test writer said no-tests but committed", n.results["1"]["reason"])

    def test_a_criterion_not_by_hand_stops_the_ticket(self):
        n = self.build(BY_HAND_TICKET + "- [ ] `sum(1, 2)` returns 3\n")
        self.assertEqual(agent_runs(n), [("/night-flow:tests 1", "tests")])
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertIn("not every acceptance criterion is marked by hand", n.results["1"]["reason"])

    def test_no_criteria_at_all_stops_the_ticket(self):
        n = self.build("# #1 Sum\n\nShow the sum.\n")
        self.assertEqual(n.results["1"]["status"], "stopped")

    def test_the_test_writer_may_answer_no_tests(self):
        n = self.build(BY_HAND_TICKET)
        schema = n.runner.claude.call_args_list[0].kwargs["schema"]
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

    REVIEW = ("ticket-review", nf.DEFAULTS["model"])  # the ticket review keeps the night's model

    def models(self, n):
        """(kind, model) of each agent run, from the --model it would get; a run without its own
        cfg uses the night's."""
        out = []
        for c in n.runner.claude.call_args_list:
            cmd = nf.agent_cmd(c.kwargs.get("cfg") or n.cfg, "x", c.args[3], Path("."))
            out.append((c.args[3], cmd[cmd.index("--model") + 1]))
        return out

    def test_no_labels_runs_every_agent_on_model(self):
        n = self.build(model="m-night")
        self.assertEqual(
            self.models(n),
            [("tests", "m-night"), ("build", "m-night"), ("ticket-review", "m-night")],
        )
        self.assertEqual(n.results["1"]["setup"], {"tests": "m-night", "build": "m-night"})

    def test_model_sonnet_label_runs_tests_and_build_on_sonnet(self):
        n = self.build(labels=["night-flow:tonight", "night-flow:model-sonnet"])
        self.assertEqual(self.models(n), [("tests", nf.SONNET), ("build", nf.SONNET), self.REVIEW])
        self.assertEqual(n.results["1"]["setup"], {"tests": nf.SONNET, "build": nf.SONNET})

    def test_tests_off_label_skips_the_test_writer(self):
        n = self.build(labels=["night-flow:tests-off"])
        self.assertEqual(
            [c.args[3] for c in n.runner.claude.call_args_list], ["build", "ticket-review"]
        )
        self.assertTrue((n.state / "wt" / "1" / ".night-flow" / "no-test-writer.md").exists())
        self.assertEqual(n.flow.ship.call_args.args[3], {})
        self.assertIsNone(n.results["1"]["setup"]["tests"])

    def test_labels_change_one_ticket_only(self):
        n = self.build(labels=["night-flow:model-sonnet", "night-flow:tests-off"])
        self.assertEqual(n.cfg["model"], nf.DEFAULTS["model"])
        self.assertEqual(nf.ticket_cfg(n.cfg, ["night-flow:model-sonnet"])["model"], nf.SONNET)
        self.assertEqual(self.models(n)[-1], self.REVIEW)  # the review runs on the night's
        self.assertEqual(self.build().results["1"]["setup"]["tests"], nf.DEFAULTS["model"])

    def test_an_unknown_night_flow_label_is_ignored_with_a_log_line(self):
        n = self.build(labels=["night-flow:tonight", "night-flow:model-sonet", "lane:a", "bug"])
        self.assertEqual(
            self.models(n),
            [("tests", nf.DEFAULTS["model"]), ("build", nf.DEFAULTS["model"]), self.REVIEW],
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
        self.assertIn(f"[no test writer, build {nf.SONNET}]", report)
        n = self.build()
        report = nf.render_report(n.state)
        self.assertIn(f"[tests {nf.DEFAULTS['model']}, build {nf.DEFAULTS['model']}]", report)


class TicketReview(unittest.TestCase):
    """#7: a fresh review of each ticket's own change before its push."""

    F1, F2 = "sum.js:4 standards: a magic number", "sum.js:9 spec: an empty list throws"
    REVIEW = ("/night-flow:ticket-review 1", "ticket-review")
    FIX = "fix"

    def wt(self, n):
        return n.state / "wt" / "1"

    def test_a_clean_review_ships_and_reads_only_the_tickets_diff(self):
        n = build()
        self.assertEqual(agent_runs(n)[-1], self.REVIEW)
        self.assertEqual(n.runner.claude.call_args.kwargs["schema"], nf.REVIEW_SCHEMA)
        self.assertIn(("git", "diff", "origin/night/2026-12-06...HEAD"), n.git)
        self.assertEqual((self.wt(n) / nf.handoff("diff")).read_text(), "+the ticket's change\n")
        self.assertEqual(n.results["1"]["review"], [])
        self.assertEqual(n.results["1"]["status"], "merged")
        n.flow.ship.assert_called_once()

    def test_findings_get_one_fix_try_then_a_second_look_then_ship(self):
        n = build(reviews=([self.F1, self.F2], []))
        runs = agent_runs(n)
        self.assertEqual(runs[2:], [self.REVIEW, runs[3], self.REVIEW])
        self.assertEqual(runs[3][1], self.FIX)
        self.assertIn("review-findings.md", runs[3][0])
        self.assertIn(f"1. {self.F1}\n2. {self.F2}\n", n.findings_seen[-1])
        # kept for later fix agents (CI, rebase), as context
        self.assertIn(f"1. {self.F1}", (self.wt(n) / nf.handoff("review-findings")).read_text())
        self.assertEqual(n.results["1"]["reviewAfterFix"], [])
        self.assertEqual(n.results["1"]["status"], "merged")

    def test_findings_that_still_stand_stop_the_ticket_with_them_as_the_reason(self):
        n = build(reviews=([self.F1, self.F2], [self.F2]))
        n.flow.ship.assert_not_called()
        self.assertEqual(n.results["1"]["status"], "stopped")
        reason = n.results["1"]["reason"]
        self.assertIn("still stand after a fix try", reason)
        self.assertIn(f"1. {self.F2}", reason)
        self.assertNotIn(self.F1, reason)
        self.assertEqual([r[1] for r in agent_runs(n)].count(self.FIX), 1)  # one fix try only

    def test_no_fix_tries_stops_at_the_first_findings(self):
        n = build(reviews=([self.F1],), maxFixTries=0)
        self.assertNotIn(self.FIX, [r[1] for r in agent_runs(n)])
        n.flow.ship.assert_not_called()
        self.assertIn(self.F1, n.results["1"]["reason"])

    def review_with_no_fix_commit(self, second_look, fix_status="done"):
        """ticket_review where the fix agent commits nothing (it thinks a finding is wrong)."""
        n = fix_night()
        n.runner.claude = mock.Mock(return_value={"status": fix_status, "message": "1 is wrong"})
        n.flow.reviewed = mock.Mock(side_effect=[[self.F1], second_look])
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()
        n.state, n.lock, n.results = wt, threading.Lock(), {}
        with patch_all("run", lambda *c, cwd=None: "0" if "rev-list" in c else ""):
            return n, n.flow.review(nf.Ticket(1, wt, "ticket/1-x", None), {"t.js": [["x"]]})

    def test_a_fix_agent_may_decline_a_wrong_finding_and_the_second_look_decides(self):
        n, reason = self.review_with_no_fix_commit(second_look=[])
        self.assertIsNone(reason)
        self.assertEqual(n.flow.reviewed.call_count, 2)
        n, reason = self.review_with_no_fix_commit(second_look=[self.F1])
        self.assertIn(f"still stand after a fix try: 1. {self.F1}", reason)

    def test_a_blocked_fix_agent_stops_and_names_the_findings(self):
        n, reason = self.review_with_no_fix_commit(second_look=[], fix_status="blocked")
        self.assertIn("the fix agent says blocked: 1 is wrong", reason)
        self.assertIn(self.F1, reason)
        n.flow.reviewed.assert_called_once()  # no second look

    def test_a_review_whose_test_run_rewrites_a_file_is_undone_and_ships(self):
        n = build(dirty=" M __snapshots__/sum.snap")
        self.assertIn(("git", "checkout", "--", "."), n.git)
        self.assertEqual(n.results["1"]["status"], "merged")

    def test_a_review_that_commits_stops_the_ticket(self):
        n = fix_night()
        n.runner.claude = mock.Mock(
            return_value={"status": "done", "message": "ok", "findings": []}
        )
        heads = iter(["a", "b"])  # HEAD before the review, HEAD after it
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()

        def fake_run(*c, cwd=None):
            return next(heads) if c[1] == "rev-parse" else ""

        with patch_all("run", fake_run), self.assertRaises(nf.TicketStop) as e:
            n.flow.reviewed(nf.Ticket(1, wt, "ticket/1-x", None))
        self.assertIn("the ticket review committed; it may only read the code", str(e.exception))

    def test_a_tree_already_dirty_before_the_review_is_not_its_doing(self):
        n = fix_night()
        n.runner.claude = mock.Mock(
            return_value={"status": "done", "message": "ok", "findings": []}
        )
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()

        def dirty(*c, cwd=None):  # setup rewrote the lockfile before the review started
            return " M package-lock.json" if c[1] == "status" else "a"

        with patch_all("run", dirty):
            self.assertEqual(n.flow.reviewed(nf.Ticket(1, wt, "ticket/1-x", None)), [])

    def test_a_blocked_review_stops_the_ticket(self):
        n = fix_night()
        n.runner.claude = mock.Mock(return_value={"status": "blocked", "message": "empty diff"})
        wt = Path(tempfile.mkdtemp())
        (wt / ".night-flow").mkdir()
        with (
            patch_all("run", lambda *c, cwd=None: "x"),
            self.assertRaises(nf.TicketStop) as e,
        ):
            n.flow.reviewed(nf.Ticket(1, wt, "ticket/1-x", None))
        self.assertIn("ticket review says blocked: empty diff", str(e.exception))


class RebaseTries(unittest.TestCase):
    """A real repo: the ticket and the night branch both change app.js (a conflict), and the
    acceptance test file test/app.test.js, which already existed: the ticket adds a test at
    the end, the night branch changes its first line (no conflict there)."""

    TEST = "test/app.test.js"

    def setUp(self):
        identity(self)  # every git call here commits, the fake agent's and the script's too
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
            subprocess.run(
                ["git", "rebase", "origin/night/2026-12-06"],
                check=False,
                cwd=wt,
                capture_output=True,
            )
            (wt / "app.js").write_text("x = 2\n")
            if test_edit:
                (wt / self.TEST).write_text(test_edit((wt / self.TEST).read_text()))
            git("add", "-A", cwd=wt)
            if finish:
                git("rebase", "--continue", cwd=wt)
            return {"status": "done", "message": "ok"}

        return mock.Mock(side_effect=claude)

    def rebase(self, claude, **cfg):
        n = fix_night(**cfg)
        n.runner.claude = claude
        return n.flow.rebase(nf.Ticket(1, self.wt, "ticket/1-x", None), {self.TEST: [["new"]]})

    def test_resolved_without_touching_the_tests_goes_on(self):
        claude = self.agent()
        self.assertIsNone(self.rebase(claude))
        self.assertEqual(claude.call_count, 1)
        self.assertEqual(
            (self.wt / self.TEST).read_text(), TEST_LINES.replace("t1\n", "T1\n") + "new\n"
        )

    def test_a_changed_acceptance_test_stops_at_once_and_is_named(self):
        claude = self.agent(test_edit=lambda t: t.replace("new\n", "weaker\n"))
        reason = self.rebase(claude)
        self.assertIn("rebase agent changed the acceptance tests", reason)
        self.assertIn(self.TEST, reason)
        self.assertEqual(claude.call_count, 1)

    def test_at_most_max_fix_tries_runs_then_stop(self):
        claude = self.agent(finish=False)
        reason = self.rebase(claude, maxFixTries=2)
        self.assertEqual(claude.call_count, 2)
        self.assertIn("2 tries", reason)

    def test_a_blocked_agent_stops_at_once(self):
        claude = mock.Mock(return_value={"status": "blocked", "message": "both sides rewrote it"})
        reason = self.rebase(claude, maxFixTries=3)
        self.assertEqual(claude.call_count, 1)
        self.assertIn("both sides rewrote it", reason)

    def test_no_tests_to_guard_still_rebases(self):
        n = fix_night()
        n.runner.claude = self.agent()
        self.assertIsNone(n.flow.rebase(nf.Ticket(1, self.wt, "ticket/1-x", None), {}))


class Kinds(unittest.TestCase):
    """#141: every stop and notable event carries its kind from where it happens; the report
    reads it instead of guessing from the words."""

    TEST = RebaseTries.TEST

    def setUp(self):
        RebaseTries.setUp(self)

    def test_a_fix_agent_that_changes_the_acceptance_tests_is_tests_changed(self):
        def claude(n, wt, prompt, kind, schema=None):
            (wt / self.TEST).write_text(TEST_LINES + "weaker\n")
            git("commit", "-qam", "fix", cwd=wt)
            return {"status": "done", "message": "ok"}

        n = fix_night()
        n.runner.claude, n.view, n.github = claude, mock.Mock(), mock.Mock()
        n.github.quiet = mock.Mock(return_value="")
        red = [{"name": "test", "link": "x/runs/5/job/1"}]
        (self.wt / ".night-flow").mkdir(exist_ok=True)  # the CI log goes there
        reason = n.flow.fix_ci(
            nf.Ticket(1, self.wt, "ticket/1-x", None), red, {self.TEST: [["new"]]}, "1/2"
        )
        self.assertTrue(reason.startswith("CI red (test); the fix agent changed"))  # as before
        gaps = gaps_of(stopped_on(n, reason))
        self.assertIn("An agent changed the acceptance tests", gaps)
        self.assertNotIn("CI went red on a PR", gaps)

    def test_a_fix_agent_that_deletes_another_test_is_tests_changed(self):
        # a fix that drops a test it didn't write would merge once CI is green
        commit(self.wt, {"test/other.test.js": "it('other')\n"}, "an older test")

        def drop(n, wt, prompt, kind, schema=None):
            git("rm", "-q", "test/other.test.js", cwd=wt)
            git("commit", "-qm", "fix: drop the flaky test", cwd=wt)
            return {"status": "done", "message": "ok"}

        n = fix_night()
        n.runner.claude, n.view, n.github = drop, mock.Mock(), mock.Mock()
        n.github.quiet = mock.Mock(return_value="")
        red = [{"name": "test", "link": "x/runs/5/job/1"}]
        (self.wt / ".night-flow").mkdir(exist_ok=True)  # the CI log goes there
        reason = n.flow.fix_ci(
            nf.Ticket(1, self.wt, "ticket/1-x", None), red, {self.TEST: [["new"]]}, "1/2"
        )
        self.assertIn(
            "the fix agent changed existing tests or CI workflows: test/other.test.js", reason
        )
        gaps = gaps_of(stopped_on(n, reason))
        self.assertIn("An agent changed the acceptance tests", gaps)
        self.assertNotIn("CI went red on a PR", gaps)

    def test_a_rebase_agent_that_changes_the_acceptance_tests_is_tests_changed(self):
        n = fix_night()
        n.runner.claude = RebaseTries.agent(
            self, test_edit=lambda t: t.replace("new\n", "weaker\n")
        )
        n.view = mock.Mock()
        reason = n.flow.rebase(nf.Ticket(1, self.wt, "ticket/1-x", None), {self.TEST: [["new"]]})
        gaps = gaps_of(stopped_on(n, reason))
        self.assertEqual(list(gaps), ["An agent changed the acceptance tests"])
        self.assertIn(self.TEST, gaps["An agent changed the acceptance tests"])

    def test_a_pr_closed_without_merging_is_closed_by_a_person(self):
        n = fix_night()
        n.view, n.sources = mock.Mock(), {}
        closed = {"state": "CLOSED", "mergeStateStatus": "UNKNOWN", "statusCheckRollup": []}
        n.github = FakeGitHub({"pr view": closed})
        result, reason = n.flow.wait(pr_ticket("https://github.com/o/r/pull/7"))
        self.assertEqual(result, "stop")
        gaps = gaps_of(stopped_on(n, reason))
        self.assertEqual(list(gaps), ["PR closed by a person"])
        self.assertIn("pull/7 was closed without merging", gaps["PR closed by a person"])

    def test_a_stop_and_its_log_line_carry_the_kind(self):
        n = fix_night()
        stopped_on(n, nf.Reason("slow-ci", "timed out after 60 min waiting for CI on x"))
        saved = json.loads((n.state / "results.json").read_text())["1"]
        self.assertEqual((saved["status"], saved["kind"]), ("stopped", "slow-ci"))
        line = (n.state / "night.log").read_text()
        self.assertRegex(line, r"^\d\d:\d\d:\d\d \[slow-ci\] TICKET STOPPED: #1 timed out")
        self.assertEqual(nf.read_log(n.state)[0].kind, "slow-ci")
        self.assertTrue(nf.read_log(n.state)[0].msg.startswith("TICKET STOPPED: #1 timed out"))

    def test_a_night_stop_keeps_its_text_and_gains_a_kind(self):
        n = fix_night()
        stopped_on(n, nf.Reason("ci", "x"))  # a state folder to stop in
        n.stop_night(nf.Reason("new-issues", "new issue(s) created during the night: #9"))
        night = json.loads((n.state / "results.json").read_text())["_night"]
        self.assertEqual(night["stops"], ["new issue(s) created during the night: #9"])
        self.assertEqual(
            night["kinds"], {"new issue(s) created during the night: #9": "new-issues"}
        )


class StuckPr(unittest.TestCase):
    """The checks are green and the script merges, but GitHub refuses (a ruleset asks for a
    review, say): the ticket stops at once with GitHub's reason, not the night (#106). Only a
    branch that moved under the merge is tried again, and stops after the stall limit."""

    PR = "https://github.com/o/r/pull/13"
    MOVED = "Base branch was modified. Review and try the merge again."

    def wait(self, refuse="Required approving review"):
        n = fix_night(requiredChecks=["test"])
        lines, t = [], [0.0]
        n.log = lambda msg, *a, **k: lines.append(msg)
        merged = []

        def view(args):
            state = "MERGED" if merged else "OPEN"
            return {
                "state": state,
                "mergeStateStatus": "BLOCKED",
                "headRefOid": "abc1234",
                "statusCheckRollup": [GREEN],
            }

        def merge(args):
            if refuse:
                return RuntimeError(f"gh pr merge failed: {refuse}")
            merged.append(args)
            return ""

        n.github = FakeGitHub({"pr view": view, "pr merge": merge})
        with (
            patch_all("clock", lambda: t[0]),
            patch_all("pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            result = n.flow.wait(pr_ticket(self.PR))
        return result, lines, n.github, t[0]

    def test_a_green_pr_merges_by_its_head_sha(self):
        result, lines, github, _ = self.wait(refuse=None)
        self.assertEqual(result, ("merged", None))
        merge = ("pr", "merge", self.PR, "--rebase", "--match-head-commit", "abc1234")
        self.assertEqual(github.once, [merge])  # the one merge, never sent twice
        self.assertEqual(lines, [])

    def test_a_refused_merge_stops_its_ticket_at_once_with_githubs_reason(self):
        result, lines, github, end = self.wait()
        self.assertEqual(
            result,
            ("stop", f"{self.PR} not merged: GitHub refused the merge: Required approving review"),
        )
        self.assertEqual(len(github.sent("pr merge")), 1)
        self.assertEqual(lines, [f"{self.PR} merge refused: Required approving review"])
        self.assertLess(end, 5 * nf.POLL)  # no 12-minute wait
        self.assertEqual(result[1].kind, "unmerged")

    def test_a_branch_that_keeps_moving_under_the_merge_stops_after_the_stall_limit(self):
        result, lines, github, end = self.wait(refuse=self.MOVED)
        self.assertEqual(result[0], "stop")
        self.assertIn("nothing changed for 12 min", result[1])
        self.assertIn(f"GitHub said: {self.MOVED}", result[1])
        self.assertEqual(len(github.sent("pr merge")), nf.MERGE_TRIES)
        self.assertEqual(lines[0], f"{self.PR} merge refused: {self.MOVED}")
        self.assertLess(end, nf.CI_TIMEOUT)
        self.assertTrue(10 * 60 <= nf.STALL_LIMIT <= 15 * 60)

    def test_the_stall_reaches_ship_as_a_ticket_reason(self):
        n = fix_night(requiredChecks=["test"])
        n.flow.rebase = mock.Mock(return_value=None)
        t = [0.0]
        view = {
            "state": "OPEN",
            "mergeStateStatus": "BLOCKED",
            "headRefOid": "abc1234",
            "statusCheckRollup": [GREEN],
        }

        n.github = FakeGitHub(
            {
                "pr create": self.PR,
                "pr view": view,
                "pr merge": RuntimeError("gh pr merge failed: blocked"),
            }
        )
        with (
            patch_all("run", lambda *c, cwd=None: ""),
            patch_all("clock", lambda: t[0]),
            patch_all("pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            pr, reason = n.flow.ship(
                nf.Ticket(1, Path("."), "ticket/1-x", None), "t", "b", [], lambda pr: None
            )
        self.assertEqual(pr, self.PR)
        self.assertEqual(reason, f"{self.PR} not merged: GitHub refused the merge: blocked")

    def test_running_checks_are_not_a_stall(self):
        # a long CI run keeps CI_TIMEOUT, not the stall limit
        n = fix_night(requiredChecks=["test"])
        t = [0.0]
        running = dict(GREEN, status="IN_PROGRESS", conclusion="")
        view = {"state": "OPEN", "mergeStateStatus": "BLOCKED", "statusCheckRollup": [running]}
        n.github = FakeGitHub({"pr view": view})
        with (
            patch_all("clock", lambda: t[0]),
            patch_all("pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            result = n.flow.wait(pr_ticket(self.PR))
        self.assertIn("timed out after 60 min", result[1])

    def test_a_stuck_pr_stops_its_ticket_not_the_night(self):
        n = TestWriterSwitch.build(
            TestWriterSwitch(), ship=("https://pr/1", "https://pr/1 not merged")
        )
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertEqual(n.stops, [])


class NotMergeable(unittest.TestCase):
    """#196: two tickets finish close together; the second one's merge call runs before GitHub
    marks its PR as conflicting, and GitHub refuses it as not mergeable. That is a conflict:
    the ticket rebases within its rebase budget, it doesn't stop as unmerged."""

    PR = "https://github.com/o/r/pull/7"
    REFUSED = (
        "Pull request https://github.com/o/r/pull/7 is not mergeable: "
        "the merge commit cannot be cleanly created."
    )

    def night(self, **cfg):
        n = fix_night(**cfg)
        n.state = Path(tempfile.mkdtemp())
        n.view = nf.View(live=False)
        n.flow.rebase = mock.Mock(return_value=None)
        n.note = mock.Mock()
        return n

    def ship_with_ci(self, refusals):
        """A green PR with CI; GitHub refuses its first `refusals` merges as not mergeable."""
        n = self.night(requiredChecks=["test"])
        t, merged, tries = [0.0], [], [0]
        view = {
            "state": "OPEN",
            "mergeStateStatus": "BLOCKED",
            "headRefOid": "abc1234",
            "statusCheckRollup": [GREEN],
        }

        def merge(args):
            tries[0] += 1
            if tries[0] <= refusals:
                return RuntimeError(f"gh pr merge failed: {self.REFUSED}")
            merged.append(args)
            return ""

        n.github = FakeGitHub(
            {
                "pr create": self.PR,
                "pr merge": merge,
                "pr view": lambda args: dict(view, state="MERGED" if merged else "OPEN"),
            }
        )
        with (
            patch_all("run", lambda *c, cwd=None: "abc1234"),
            patch_all("try_run", mock.Mock()),
            patch_all("close_worktree", lambda *a: None),
            patch_all("clock", lambda: t[0]),
            patch_all("pause", lambda s: t.__setitem__(0, t[0] + s)),
        ):
            pr, reason = n.flow.ship(
                nf.Ticket(1, Path("."), "ticket/1-x", None), "t", "b", [], lambda pr: None
            )
        return n, pr, reason, tries[0]

    def test_ci_a_not_mergeable_refusal_rebases_then_merges(self):
        n, _, reason, tries = self.ship_with_ci(refusals=1)
        self.assertIsNone(reason)
        self.assertEqual(tries, 2)
        self.assertEqual(n.flow.rebase.call_count, 2)  # the first push's, then the conflict's
        self.assertEqual(n.flow.budget(Path(".")).attempt("rebase"), "1/2")

    def test_ci_a_refusal_that_keeps_coming_stops_with_the_rebase_budget(self):
        _, pr, reason, tries = self.ship_with_ci(refusals=99)
        self.assertEqual(reason.kind, "rebase")
        self.assertIn(f"{pr} still conflicts with night/2026-12-06 after 2 tries", reason)
        self.assertEqual(tries, 3)

    def gaps_after(self, n):
        """The report's gaps for a night whose only ticket #1 merged after the notes `n` made."""
        log = []
        for i, c in enumerate(n.note.call_args_list):
            kind = c.kwargs.get("kind")
            log.append(f"22:00:{i:02d} {f'[{kind}] ' if kind else ''}{c.args[0]}")
        state = night_state(
            {"_night": {"pid": 0}, "1": {"title": "t", "status": "merged", "pr": self.PR}}, log
        )
        return nf.gaps(nf.read_night(state))

    def test_a_refusal_the_rebase_handled_is_no_unmerged_gap(self):
        # #227: the conflict's own lines say what happened; "refused a green PR" isn't true
        n, _, reason, _ = self.ship_with_ci(refusals=1)
        self.assertIsNone(reason)
        self.assertNotIn("unmerged", self.gaps_after(n))

    def test_merge_result_takes_it_as_a_conflict(self):
        _, action = nf.merge_result(nf.wait_start(0), self.REFUSED, self.PR)
        self.assertEqual(action, ("done", "conflict", None))
        _, action = nf.merge_result(nf.wait_start(0), "Required approving review", self.PR)
        self.assertEqual(action[:2], ("done", "stop"))
        self.assertEqual(action[2].kind, "unmerged")

    def test_a_long_refusal_keeps_whole_words(self):
        n = fix_night()
        n.methods = ["rebase"]
        words = " ".join(f"word{i}" for i in range(200))
        n.github = mock.Mock()
        n.github.gh = mock.Mock(side_effect=RuntimeError(f"gh pr merge failed: {words}"))
        error = n.shipper.merge(self.PR, "abc")
        self.assertLessEqual(len(error), 300)
        self.assertTrue(error.startswith("…word"), error)
        self.assertTrue(error.endswith("word199"))
        self.assertTrue(set(error[1:].split()) <= set(words.split()))


class DefaultBranch(unittest.TestCase):
    """#112: a repo whose default branch isn't `main`; its tests don't run here (#262)."""

    def setUp(self):
        identity(self)
        root = Path(tempfile.mkdtemp())
        self.origin, self.top = root / "origin", root / "app"
        git("init", "-q", "--bare", "-b", "master", str(self.origin), cwd=root)
        git("clone", "-q", str(self.origin), str(self.top), cwd=root)
        commit(self.top, {"app.js": "x = 1\n"}, "base")
        git("push", "-q", "origin", "HEAD:refs/heads/master", cwd=self.top)
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)

    def night(self, **cfg):
        n = fix_night(**cfg)
        n.repo, n.default, n.state = "o/app", "master", Path(tempfile.mkdtemp())
        n.warned = []
        n.warn = lambda line, *a, **k: n.warned.append(line)
        n.github = FakeGitHub(
            {"issue list": [{"number": 1, "title": "t", "body": "b", "labels": []}]}
        )
        return n

    def test_a_master_repo_runs_a_night(self):
        n = self.night()
        snap = n.open_night()
        self.assertEqual(snap["tickets"], [1])
        start = git("rev-parse", "origin/master", cwd=self.top)
        self.assertEqual(git("rev-parse", "origin/night/2026-12-06", cwd=self.top), start)
        self.assertEqual(git("rev-parse", "night-start-2026-12-06", cwd=self.top), start)

    def test_a_ticket_assigned_to_someone_else_is_not_warned_again_when_the_night_opens(self):
        # #205: the preflight warns about it, once
        n = self.night()
        n.github = FakeGitHub(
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
        n.open_night()
        self.assertEqual(n.warned, [])

    def test_no_test_command_runs_before_the_first_ticket(self):
        # #262: the default branch's tests no longer run here; CI's last run says what fails
        (self.top / "package.json").write_text('{"scripts": {"test": "exit 1"}}')
        n = queue_night([1])
        n.default = "master"
        ran = []
        with (
            patch_all("run_command", lambda *a, **k: ran.append(a) or (0, "")),
            patch_all("POLL", 0.01),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
        self.assertEqual(n.results["1"]["status"], "merged")
        self.assertEqual(ran, [])
        self.assertFalse((n.state / "already-failing.md").exists())

    def known_night(self, runs, jobs):
        """A night (#254) whose GitHub answers `gh run list` with `runs` and each `gh run view`
        with `jobs`; return its folder once it ran."""
        n = queue_night([1])
        n.default = "master"
        n.github = FakeGitHub({"run view": {"jobs": jobs}, "run list": runs})
        ran = []
        with (
            patch_all("run_command", lambda *a, **k: ran.append(a) or (0, "")),
            patch_all("POLL", 0.01),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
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
        return [c.args[2] for c in n.runner.claude.call_args_list] + review.prompts

    RED_RUN = ({"databaseId": 41, "headSha": "abc1234def", "conclusion": "failure"},)
    RED_JOBS = (
        {"name": "lint", "conclusion": "success"},
        {"name": "e2e (chromium)", "conclusion": "failure"},
    )

    def test_a_check_that_failed_on_the_default_branch_is_named_once_in_every_prompt(self):
        n = self.known_night(self.RED_RUN, self.RED_JOBS)
        self.assertTrue(any(c[:2] == ("run", "list") and "master" in c for c in n.github.calls))
        prompts = self.prompts(n.state)
        self.assertEqual(len(prompts), 7)
        for prompt in prompts:
            self.assertEqual(prompt.count("e2e (chromium)"), 1, prompt)
            self.assertNotIn("lint", prompt.split(nf.NIGHT_RULES)[-1], prompt)

    def test_a_green_last_run_lists_nothing(self):
        green = [{"databaseId": 42, "headSha": "abc1234def", "conclusion": "success"}]
        n = self.known_night(green, [{"name": "e2e (chromium)", "conclusion": "success"}])
        self.assertFalse((n.state / "already-failing.md").exists())
        for prompt in self.prompts(n.state):
            self.assertTrue(prompt.endswith(nf.NIGHT_RULES), prompt)

    def test_every_agent_and_review_is_told_those_failures_are_not_theirs(self):
        skills = HERE.parent / "skills"
        # every agent's prompt carries the rule (#208); each review says what it means there
        self.assertIn(".night-flow/already-failing.md", nf.NIGHT_RULES)
        self.assertIn("don't count them as findings", nf.NIGHT_RULES)
        for name in ("ticket-review", "review"):
            text = (skills / name / "SKILL.md").read_text()
            self.assertIn("unless it already failed before tonight", text, name)
