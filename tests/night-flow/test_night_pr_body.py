"""The night PR's description (#440): built by the script from the night's files, for the
owner's morning."""

import unittest

from fakes import nf, night_state

PR = "https://github.com/o/r/pull/50"
FINDINGS = ["api.js:3 PATCH mutates first", "list.js:9 ignores a repeat"]
NIGHT = {
    "1": {
        "status": "merged",
        "title": "Sum",
        "pr": "https://github.com/o/r/pull/11",
        "summary": "Adds sum() to the API.\n\nIt also rounds:\n- halves up",
        "decisions": ["Rounds halves up: the ticket names no rounding"],
        "redFlags": [{"flag": "ruff.toml: the lint config changed", "why": "the ticket asks"}],
        "byHand": [
            {"criterion": "Checked by hand: the page shows the sum", "command": "npm run demo"},
            {"criterion": "A manual look at `npm run docs`", "command": "npm run docs"},
        ],
    },
    "2": {
        "status": "stopped",
        "title": "Export",
        "reason": "CI still red after 2 fix tries",
        "kind": "ci",
        "cleaned": True,
    },
    "_night": {"nightPr": {"url": PR, "green": True}, "notReady": {"4": "blocked by #2"}},
}
FIX = {
    "findings": FINDINGS,
    "status": "merged",
    "pr": "https://github.com/o/r/pull/12",
    "left": {"2": "needs the owner"},
    "danger": "PATCH now validates first: a partial save fails",
}


def log(at):
    at("22:00:00").started(1, "Sum", "")
    at("23:30:00").merged(1)


def body(results=None, fix=FIX, **kw):
    state = night_state(
        NIGHT if results is None else results,
        log=log,
        runs={"1-build-221000.json": {"total_cost_usd": 1.25}},
        snapshot={"tickets": [1, 2, 4]},
        fix=fix,
        **kw,
    )
    (state / "review.md").write_text("# Review\n")
    (state / "follow-ups.json").write_text(
        '[{"ticket": 1, "title": "Add a lint step", "why": "the repo has none"}]'
    )
    return nf.night_pr_body(state)


class Sections(unittest.TestCase):
    def test_its_headings_in_order(self):
        heads = [x for x in body().splitlines() if x.startswith("## ")]
        self.assertEqual(
            heads,
            [
                "## Summary",
                "## Before → after",
                "## Decisions made without you",
                "## Risks",
                "## Your checklist",
                "## Follow-ups",
            ],
        )

    def test_the_summary_counts_cost_time_ci_and_each_stop(self):
        text = body()
        self.assertIn("- 1 merged, 1 stopped, 1 not started · $1.25 · 1 h 30 min", text)
        self.assertIn("- CI on this PR: green", text)
        self.assertIn(
            "- Stopped: #2 Export: CI still red after 2 fix tries; the next night redoes it", text
        )
        self.assertIn("- Not started: #4 (blocked by #2)", text)

    def test_each_merged_ticket_before_and_after_with_its_pr(self):
        self.assertIn(
            "- **#1 Sum** → Adds sum() to the API. (https://github.com/o/r/pull/11)", body()
        )

    def test_each_ticket_s_decisions(self):
        self.assertIn("- #1: Rounds halves up: the ticket names no rounding", body())

    def test_risks_accepted_red_flags_review_findings_and_by_hand_checks(self):
        text = body()
        self.assertIn(
            "- #1 red flag accepted: ruff.toml: the lint config changed. Why: the ticket asks",
            text,
        )
        self.assertIn(f"- Night review finding 1, fixed: {FINDINGS[0]}", text)
        self.assertIn(f"- Night review finding 2, left (needs the owner): {FINDINGS[1]}", text)
        self.assertIn("- Only you can check: 2 by-hand criteria (your checklist)", text)
        self.assertIn("- The night fix's merge danger: PATCH now validates first", text)

    def test_the_checklist_gives_each_by_hand_criterion_its_command(self):
        text = body()
        self.assertIn("- [ ] #1 Checked by hand: the page shows the sum: `npm run demo`", text)
        self.assertIn("- [ ] #1 A manual look at `npm run docs`\n", text)  # named once

    def test_follow_ups(self):
        self.assertIn("- Add a lint step (#1): the repo has none", body())

    def test_a_quiet_night_says_none(self):
        text = body({"1": {"status": "merged", "title": "Sum"}}, fix=None)
        self.assertIn("## Decisions made without you\n\nNone.", text)
        self.assertIn("- Night review: no findings", text)
        self.assertIn("## Your checklist\n\nNothing to check by hand.", text)

    def test_a_stopped_ci_and_fix_say_why(self):
        results = {
            **NIGHT,
            "_night": {"nightPr": {"url": PR, "stopped": "CI still red after 2 fix tries"}},
        }
        fix = {**FIX, "status": "stopped", "reason": "setup failed: npm ERR! 404"}
        text = body(results, fix=fix)
        self.assertIn("- CI on this PR: stopped: CI still red after 2 fix tries", text)
        self.assertIn("- Night review fix stopped: setup failed: npm ERR! 404", text)
        self.assertIn(f"- Night review finding 1, left: {FINDINGS[0]}", text)


class Quiet(unittest.TestCase):
    """#484 L7: agents' text in a PR body or comment notifies no one and closes no issue."""

    def test_mentions_go_in_backticks_with_their_punctuation_outside(self):
        self.assertEqual(
            nf.quiet("Thanks @alice, @acme/web. And @bob-2!"),
            "Thanks `@alice`, `@acme/web`. And `@bob-2`!",
        )

    def test_mentions_in_urls_emails_and_code_stay(self):
        text = (
            "See https://example.com/@alice/post, mail a@b.io, `@x` and ``a ` @y`` "
            "and\n```\n@z\n```"
        )
        self.assertEqual(nf.quiet(text), text)

    def test_every_closing_reference_closes_nothing(self):
        self.assertEqual(
            nf.quiet(
                "Fixes #9. Closes o/r#8, resolves https://github.com/o/r/issues/7 and "
                "fixes [#6](https://github.com/o/r/issues/6)."
            ),
            "Fixes issue #9. Closes issue o/r#8, resolves issue "
            "https://github.com/o/r/issues/7 and fixes issue [#6](https://github.com/o/r/issues/6).",
        )

    def test_a_partial_ticket_s_issue_comment_is_quiet_too(self):
        self.assertEqual(
            nf.merged_comment("night/x", "https://pr/1", "fixes #9 for @alice"),
            "Merged into night/x by https://pr/1. The issue stays open: the change is partial "
            "(fixes issue #9 for `@alice`).",
        )


class Capped(unittest.TestCase):
    def test_a_long_night_s_body_stays_under_github_s_limit_and_points_to_the_report(self):
        many = {
            str(k): {
                "status": "merged",
                "title": f"Ticket {k}",
                "summary": "x" * 900,
                "decisions": ["y" * 900] * 3,
            }
            for k in range(1, 80)
        }
        text = body({**many, "_night": NIGHT["_night"]})
        self.assertLessEqual(len(text), 60000)
        self.assertTrue(text.startswith("## Summary"))
        self.assertIn("report.md", text.splitlines()[-1])


class CleanedNight(unittest.TestCase):
    def test_a_night_with_no_snapshot_still_has_a_body(self):
        # `night-flow review` on a cleaned night: no snapshot.json
        state = night_state({"1": {"status": "merged", "title": "Sum"}})
        (state / "snapshot.json").unlink()
        self.assertIn("1 merged, 0 stopped, 0 not started", nf.night_pr_body(state))


class InTheReport(unittest.TestCase):
    def test_the_report_says_the_night_pr_s_ci(self):
        results = {**NIGHT, "_night": {"nightPr": {"url": PR, "stopped": "CI still red"}}}
        self.assertIn(
            f"Night PR {PR}: CI stopped: CI still red", nf.render_report(night_state(results))
        )


class FindingsLeft(unittest.TestCase):
    """#512: what the review left the owner counts only the review's own findings."""

    def test_a_number_outside_the_findings_is_not_counted_or_quoted(self):
        fix = {"findings": FINDINGS, "left": {"7": "made up", "2": "the owner's call"}}
        self.assertEqual(
            nf.findings_left(fix), "the review left 1 finding for you to decide: the owner's call"
        )
        self.assertIsNone(nf.findings_left({"findings": FINDINGS, "left": {"3": "x"}}))


if __name__ == "__main__":
    unittest.main()
