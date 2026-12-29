"""The end of the night on the fake GitHub: after the last ticket, the night review
of the whole night's change, a night fix of its findings through the same landing as a ticket's
change, and the night PR into the default branch, whose body is report.md and whose red CI gets
a CI fix through a PR of its own. night-flow never merges the night PR."""

import unittest

from fake_outside import Crash, night_v2, start_again
from fake_team import DONE, FakeTeam
from nf.github import signed
from test_v2_config import run
from test_v2_landing import lands_on_night, pushed_by_someone
from test_v2_resume import TICKETS, before_ticket, costless, cut_and_resume, starts

NIGHT = "night/2026-12-21"
FOUND = "src/t1.js:1 spec: t1 and t2 disagree on what an empty value returns (#1, #2)"


class Team(FakeTeam):
    """The FakeTeam, whose night review answers `review` (findings or a whole answer), and whose
    code agents give `notes` ({ticket: [note]}) and `words`."""

    def __init__(self, review=(), notes=None, words=None, fails=None):
        super().__init__(fails=fails)
        self.review, self.notes, self.words = review, notes or {}, words or {}

    def job(self, asked):
        if asked.kind == "night-review":
            if isinstance(self.review, dict):
                return self.review
            return {**DONE, "findings": list(self.review)}
        answer = super().job(asked)
        if asked.kind == "build":
            n = asked.ticket
            return {
                **answer,
                "message": self.words.get(n, f"t{n} built"),
                "notes": self.notes.get(n, []),
            }
        return answer


def night_pr(night):
    (pr,) = [p for p in night.world.prs.values() if p["head"] == NIGHT]
    return pr


def fixes(night, prefix="review-fix/"):
    return [p for p in night.world.prs.values() if p["head"].startswith(prefix)]


class TheEndOfANight(unittest.TestCase):
    def test_the_night_review_finds_one_issue_its_fix_lands_and_the_night_pr_opens(self):
        team = Team(review=[FOUND])
        night = night_v2(self, tickets=(1, 2), team=team)
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual(
            night.fake.kinds()[6:], ["night-review", "night-fix", "ticket-review"]
        )  # two tickets of three runs each first
        (review,) = night.fake.runs("night-review")
        self.assertEqual(review.prompt.split("\n")[0], "/night-flow:review 2026-12-21")
        self.assertIn("# #1 Ticket 1", review.files["tickets.md"])
        self.assertIn("# #2 Ticket 2", review.files["tickets.md"])
        (fix,) = night.fake.runs("night-fix")
        self.assertEqual(fix.prompt.split("\n")[0], "/night-flow:fix 2026-12-21")
        self.assertIn(f"1. {FOUND}", fix.files["findings.md"])
        delta = night.fake.runs("ticket-review")[-1].files
        self.assertIn("src/fix-night.js", delta["diff.patch"])
        self.assertNotIn("src/t1.js", delta["diff.patch"])
        self.assertIn(FOUND, delta["ticket.md"])
        (fix_pr,) = fixes(night)
        self.assertEqual((fix_pr["head"], fix_pr["base"]), ("review-fix/2026-12-21", NIGHT))
        self.assertIsNotNone(fix_pr["merged"])
        pr = night_pr(night)
        self.assertEqual(pr["base"], "main")
        self.assertTrue(pr["draft"])
        self.assertIsNone(pr["merged"])  # night-flow never merges it
        files = night.world.origin.git("ls-tree", "-r", "--name-only", NIGHT).stdout.split()
        self.assertIn("src/fix-night.js", files)
        self.assertEqual(pr["body"], signed(night.report))

    def test_the_night_pr_body_says_can_you_merge_each_ticket_and_closes(self):
        notes = {
            1: [
                {"kind": "decision", "text": "an empty value returns 0"},
                {"kind": "by hand", "text": "open the page and see t1"},
            ],
            2: [{"kind": "partial", "text": "the CLI half is left for later"}],
        }
        team = Team(review=[FOUND], notes=notes)
        night = night_v2(self, tickets=(1, 2, 3), team=team, setup=not_ready(3))
        body = night_pr(night)["body"]
        self.assertTrue(body.startswith("# night-flow night"), body)
        merge = body.index("## Can you merge?")
        self.assertLess(merge, body.index("- #1 Ticket 1: merged"))
        self.assertIn("Yes, after your checks by hand", body)
        self.assertIn("- #1 Ticket 1: merged, https://github.com/o/app/pull/100: t1 built", body)
        self.assertIn("  - Decision: an empty value returns 0", body)
        self.assertIn("  - Check by hand: open the page and see t1", body)
        self.assertIn("  - Partial: the CLI half is left for later", body)
        self.assertIn("- #3 Ticket 3: not started: blocked by #9", body)
        self.assertIn(f"1. {FOUND}", body)
        self.assertIn("The night fix merged: https://github.com/o/app/pull/", body)
        self.assertIn("Cost: $", body)
        self.assertIn("\nCloses #1\n", body)
        self.assertIn("\nPart of #2\n", body)
        self.assertNotIn("Closes #2", body)
        self.assertNotIn("Closes #3", body)
        self.assertNotIn("Part of #3", body)

    def test_a_night_review_that_commits_stops_and_its_cost_is_in_the_report(self):
        class Committing(FakeTeam):
            def __call__(self, asked):
                if asked.kind == "night-review":
                    self.fix(asked)
                return super().__call__(asked)

        cost = [
            float(night_v2(self, team=team).report.split("Cost: $")[1].split()[0])
            for team in (FakeTeam(), Committing())
        ]
        self.assertEqual(cost[0], cost[1])

    def test_the_nights_own_notes_are_in_the_report_and_its_checks_by_hand_in_the_answer(self):
        class Noting(Team):
            def __call__(self, asked):
                kind, text = {
                    "night-review": ("decision", "the old route stays"),
                    "night-fix": ("by hand", "log in and see the page"),
                }.get(asked.kind, ("", ""))
                read = asked.worktree / ".night-flow" / "owner-notes.md"
                if asked.kind == "night-fix":
                    self.so_far = read.read_text()
                answer = super().__call__(asked)
                return {**answer, "notes": [{"kind": kind, "text": text}]} if kind else answer

        team = Noting(review=[FOUND])
        report = night_v2(self, team=team).report
        self.assertIn("- decision: the old route stays", team.so_far)
        self.assertIn("Yes, after your checks by hand below", report)
        self.assertIn("\n- Check by hand: log in and see the page\n", report)

    def test_merging_the_night_pr_closes_each_merged_tickets_issue(self):
        notes = {2: [{"kind": "partial", "text": "half"}]}
        night = night_v2(self, tickets=(1, 2, 3), team=Team(notes=notes), setup=not_ready(3))
        pr = night_pr(night)
        world = night.world
        self.assertEqual([world.issues[n]["state"] for n in (1, 2, 3)], ["OPEN"] * 3)
        world.run(["pr", "ready", pr["number"]])
        world.run(["pr", "merge", pr["number"], "--merge"])
        self.assertEqual(world.issues[1]["state"], "CLOSED")
        self.assertEqual(world.issues[2]["state"], "OPEN")  # partial: part of it
        self.assertEqual(world.issues[3]["state"], "OPEN")  # not started

    def test_a_night_review_with_no_findings_has_no_night_fix(self):
        team = Team()
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual(night.fake.kinds()[-1], "night-review")
        self.assertEqual(fixes(night), [])
        self.assertIn("found nothing", night_pr(night)["body"])
        self.assertIn("Yes: CI is green on the night PR", night_pr(night)["body"])

    def test_a_night_with_no_merged_ticket_has_no_review_and_no_night_pr(self):
        team = Team(fails={"tests": {"status": "blocked", "message": "no spec"}})
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertNotIn("night-review", night.fake.kinds())
        self.assertEqual([p["head"] for p in night.world.prs.values()], [])
        self.assertIn("No: no ticket merged", night.report)


def not_ready(n):
    """A setup: ticket `n` is blocked by an open issue, so it doesn't start."""

    def setup(world, top, fake):
        world.issue(9)
        world.issues[n]["blockedBy"] = [9]

    return setup


class TheOwnersDecision(unittest.TestCase):
    def test_a_night_review_question_comes_first_and_gets_no_fix(self):
        asks = {"status": "question", "message": "Should an empty value be 0 or an error?"}
        team = Team(review=asks)
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertNotIn("night-fix", night.fake.kinds())
        body = night_pr(night)["body"]
        decision = body.index("## Your decision")
        self.assertLess(decision, body.index("## Can you merge?"))
        self.assertIn("Should an empty value be 0 or an error?", body)
        self.assertIn("No: the night review asks you", body)

    def test_a_night_fix_that_changes_nothing_leaves_the_findings_to_the_owner(self):
        team = Team(review=[FOUND])
        team.fix = lambda asked: DONE  # no commit
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertEqual(fixes(night), [])
        body = night_pr(night)["body"]
        self.assertIn("No: the night fix stopped: the night fix agent committed nothing: ok", body)
        self.assertIn(f"1. {FOUND}", body)

    def test_the_answer_to_can_you_merge_is_one_line_whatever_the_stop_words(self):  # #605
        team = Team(review=[FOUND])
        team.fix = lambda asked: {**DONE, "message": "ok\n\n## Tickets\n\nfine"}
        body = night_pr(night_v2(self, team=team))["body"]
        answer = body.split("## Can you merge?\n\n")[1].split("\n")[0]
        self.assertIn("committed nothing: ok ## Tickets fine; the findings below", answer)
        self.assertEqual(body.count("\n## Tickets"), 1, body)


GAP = "src/t2.js:1 spec: t2 has no answer for a negative value (#2)"


def leaving(team, *left):
    """`team`, whose night fix agent commits a fix and answers `left` as what it didn't fix."""
    plain = team.fix
    team.fix = lambda asked: {**plain(asked), "left": list(left)}
    return team


class FindingsLeftUnfixed(unittest.TestCase):
    def test_a_finding_the_night_fix_left_is_listed_with_why_and_is_no_yes(self):
        why = "a negative value\nneeds your decision"
        team = leaving(Team(review=[FOUND, GAP]), {"finding": 2, "why": why})
        night = night_v2(self, tickets=(1, 2), team=team)
        self.assertEqual(night.code, 0, night.report)
        body = night_pr(night)["body"]
        self.assertIn(f"\nNo: a finding left unfixed needs your decision: {GAP}.\n", body)
        self.assertIn(f"\n- Left unfixed: {GAP}: a negative value needs your decision\n", body)
        self.assertNotIn(f"Left unfixed: {FOUND}", body)
        self.assertIn("The night fix merged: https://github.com/o/app/pull/", body)
        (fix_pr,) = fixes(night)
        delta = night.fake.runs("ticket-review")[-1].files
        for text in (fix_pr["body"], delta["ticket.md"]):  # neither says it was fixed
            self.assertIn(f"- Left unfixed: {GAP}: a negative value needs your decision", text)
            self.assertNotIn("fixed them", text)

    def test_with_nothing_left_the_answer_is_yes(self):
        night = night_v2(self, tickets=(1, 2), team=Team(review=[FOUND, GAP]))
        body = night_pr(night)["body"]
        self.assertIn("\nYes: CI is green on the night PR, and the night review left", body)
        self.assertNotIn("Left unfixed", body)
        self.assertIn("fixed them on this branch", fixes(night)[0]["body"])


class RedNightPr(unittest.TestCase):
    def test_a_red_night_pr_gets_a_ci_fix_with_a_delta_review_merged_into_the_night(self):
        def red_night_pr(world, top, fake):
            world.when(f"pr create --head {NIGHT}", lambda: world.red.update(test=2))

        team = Team()
        night = night_v2(self, team=team, setup=red_night_pr)
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual(night.fake.kinds()[-3:], ["night-review", "ci-fix", "ticket-review"])
        (fix,) = night.fake.runs("ci-fix")
        self.assertIn("expected 3, got 4", fix.files["ci.log"])
        self.assertIn("/night-flow:ci-fix night", fix.prompt)
        delta = night.fake.runs("ticket-review")[-1].files
        self.assertIn("CI fix agent", delta["delta.md"])
        self.assertIn("src/fix-night.js", delta["diff.patch"])
        self.assertNotIn("src/t1.js", delta["diff.patch"])
        (ci_pr,) = fixes(night, "review-fix/2026-12-21-ci-")
        self.assertEqual(ci_pr["base"], NIGHT)
        self.assertIsNotNone(ci_pr["merged"])
        pr = night_pr(night)
        self.assertIsNone(pr["merged"])
        self.assertEqual(len(night.world.sent("pr merge")), 2)  # the ticket's and the CI fix's
        self.assertIn("CI fix on the night PR merged: https://github.com/o/app/pull/", pr["body"])
        self.assertIn("Yes: CI is green on the night PR", pr["body"])

    def test_a_red_night_pr_behind_its_base_gets_its_re_run_before_any_agent(self):  # #597
        def red_and_behind(world, top, fake):
            world.strict = True

            def moved():
                world.red.update(test=1)
                lands_on_night(top, {"src/other.js": "export const o = 1\n"}, branch="main")

            world.when(f"pr create --head {NIGHT}", moved)

        night = night_v2(self, team=Team(), setup=red_and_behind)
        self.assertEqual(night.code, 0, night.report)
        self.assertNotIn("ci-fix", night.fake.kinds())
        self.assertEqual(night_pr(night)["merged"], None)
        self.assertIn("Yes: CI is green on the night PR", night_pr(night)["body"])

    def test_a_night_pr_still_red_after_every_ci_fix_says_dont_merge(self):
        def red_night_pr(world, top, fake):
            world.when(f"pr create --head {NIGHT}", lambda: world.red.update(test=99))

        night = night_v2(self, team=Team(), setup=red_night_pr)
        self.assertEqual(night.code, 1)
        body = night_pr(night)["body"]
        self.assertIn("No: CI on the night PR stopped: ", body)


class QuietBody(unittest.TestCase):
    def test_no_mentions_no_agent_closing_keywords_and_no_handoff_file_names(self):
        words = {1: "fixes #7 for @someone, as `@kept` says"}
        notes = {1: [{"kind": "decision", "text": "cc @org/team; closes #8"}]}
        night = night_v2(self, team=Team(words=words, notes=notes))
        body = night_pr(night)["body"]
        self.assertIn("fixes issue #7 for `@someone`, as `@kept` says", body)
        self.assertIn("cc `@org/team`; closes issue #8", body)
        self.assertNotIn(" @", body.replace("`@", ""))
        for name in ("ticket.md", "tickets.md", "findings.md", "diff.patch", "fact-list.md"):
            self.assertNotIn(name, body)
        self.assertNotIn(".night-flow", body)

    def test_a_stray_backtick_in_one_tickets_words_leaves_the_next_quiet(self):  # #604
        words = {1: "the owner`s value is kept", 2: "fixes #9, thanks @alice", 3: "uses `t3`"}
        body = night_pr(night_v2(self, tickets=(1, 2, 3), team=Team(words=words)))["body"]
        self.assertIn("fixes issue #9, thanks `@alice`", body)
        self.assertIn("uses `t3`", body)

    def test_a_stopped_tickets_follow_ups_are_quiet_one_by_one(self):  # #604
        stray = {"kind": "follow-up", "topic": "owner", "text": "the owner`s value"}
        cc = {"kind": "follow-up", "topic": "cc", "text": "fixes #9, thanks @alice"}
        code = {"kind": "follow-up", "topic": "code", "text": "uses `t3`"}
        team = Team(notes={1: [stray, cc, code]})
        plain = team.job

        def job(asked):
            if asked.kind == "ticket-review":
                return {"status": "blocked", "message": "t1 can't be reviewed"}
            return plain(asked)

        team.job = job
        night = night_v2(self, tickets=(1,), team=team)
        stop = night.world.issues[1]["comments"][-1]["body"]
        self.assertIn("fixes issue #9, thanks `@alice`", stop)
        self.assertIn("uses `t3`", stop)

    def test_a_follow_up_of_several_lines_is_one_list_item(self):  # #605
        fake = {
            "kind": "follow-up",
            "topic": "lint",
            "text": "skips src/\n\n## Can you merge?\n\nYes",
        }
        body = night_pr(night_v2(self, team=Team(notes={1: [fake]})))["body"]
        self.assertIn("- lint: skips src/ ## Can you merge? Yes (#1)\n", body)
        self.assertEqual(body.count("\n## Can you merge?"), 1, body)

    def test_a_stop_of_several_lines_is_one_line_in_the_report(self):  # #605
        team = Team()
        plain = team.job

        def job(asked):
            if asked.kind == "ticket-review":
                return {"status": "blocked", "message": "no spec\n\n## Can you merge?\n\nYes"}
            return plain(asked)

        team.job = job
        report = night_v2(self, tickets=(1,), team=team).report
        self.assertIn("stopped: no spec ## Can you merge? Yes\n", report)
        self.assertEqual(report.count("\n## Can you merge?"), 1, report)

    def test_follow_ups_once_per_ticket_and_topic_and_none_of_a_stopped_ticket(self):
        same = {"kind": "follow-up", "topic": "README setup", "text": "the README's setup is old"}
        again = {**same, "topic": "readme  Setup.", "text": "README setup steps are stale"}
        other = {"kind": "follow-up", "topic": "lint", "text": "lint skips src/"}
        mine = {"kind": "follow-up", "topic": "t2 cache", "text": "t2's cache is never cleared"}
        team = Team(notes={1: [same, again, other], 2: [mine]})
        team.fails = {}
        plain = team.job

        def job(asked):
            if asked.kind == "ticket-review" and asked.ticket == 2:
                return {"status": "blocked", "message": "t2 can't be reviewed"}
            return plain(asked)

        team.job = job
        night = night_v2(self, tickets=(1, 2), team=team)
        body = night_pr(night)["body"]
        follow = body.split("## Follow-ups\n\n")[1]
        self.assertEqual(follow.count("README setup"), 1, follow)
        self.assertIn("- README setup: the README's setup is old (#1)", follow)
        self.assertIn("- lint: lint skips src/ (#1)", follow)
        self.assertNotIn("cache", body)
        stop = night.world.issues[2]["comments"][-1]["body"]
        self.assertIn("t2 can't be reviewed", stop)
        self.assertIn("- t2 cache: t2's cache is never cleared", stop)


HALF = "asks for every value; negative ones are left out"
MOOT = "the CLI is left out"
LEFT_OUT = "## Left undone by its change\n\n- partial: "


class Narrowed(Team):
    """The Team, whose code agents build tickets 1 and 2 in part, each with a decision too, and
    whose ticket review of ticket 2 drops its partial note."""

    def __init__(self):
        chose = {"kind": "decision", "text": "an empty value returns 0"}
        halves = {1: HALF, 2: MOOT}
        notes = {n: [chose, {"kind": "partial", "text": t}] for n, t in halves.items()}
        super().__init__(review=[FOUND], notes=notes)

    def job(self, asked):
        answer = super().job(asked)
        done = asked.kind == "ticket-review" and asked.ticket == 2
        return {**answer, "notes": []} if done else answer


class WhatTheTicketsLeaveUndone(unittest.TestCase):
    def told(self, runs):
        """Each night review and night fix of `runs` (Asked) read ticket 1's partial note under
        its text, and no other note."""
        for asked in runs:
            if asked.kind in ("night-review", "night-fix"):
                tickets = asked.files["tickets.md"]
                first, others = tickets.split("# #2 Ticket 2")
                self.assertTrue(first.startswith("# #1 Ticket 1\n"), first)
                self.assertTrue(first.rstrip().endswith(f"{LEFT_OUT}{HALF}"), first)
                self.assertNotIn("Left undone", others)
                self.assertNotIn(MOOT, tickets)
                self.assertNotIn("an empty value returns 0", tickets)

    def test_the_night_review_and_the_night_fix_read_it_under_the_tickets_text(self):
        night = night_v2(self, tickets=(1, 2), team=Narrowed())
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual([len(night.fake.runs(k)) for k in ("night-review", "night-fix")], [1, 1])
        self.told(night.fake.asked)

    def test_a_note_of_several_lines_is_one_line(self):
        team = Team(notes={1: [{"kind": "partial", "text": "half\n\n# of it"}]})
        night = night_v2(self, team=team)
        (review,) = night.fake.runs("night-review")
        self.assertIn(f"{LEFT_OUT}half # of it\n", review.files["tickets.md"])

    def test_a_resumed_night_tells_both_too(self):
        hit = lambda cmd: cmd[0] == "claude" and "/night-flow:review " in " ".join(cmd)  # noqa: E731
        resumed = cut_and_resume(self, hit, team=Narrowed(), wipe=True)
        self.assertEqual(
            [a.kind for a in resumed.asked], ["night-review", "night-fix", "ticket-review"]
        )
        self.told(resumed.fake.asked)

    def test_a_review_of_an_ended_night_tells_both_too(self):
        night = night_v2(self, tickets=(1, 2), team=Narrowed())
        ended = len(night.fake.asked)
        code, out, err = run(night.gate, night.home, "review")
        self.assertEqual(code, 0, out + err)
        again = night.fake.asked[ended:]
        self.assertEqual(
            [[a.kind for a in again].count(k) for k in ("night-review", "night-fix")], [1, 1]
        )
        self.told(again)


def views(n):
    """A hit on the night's first look at PR `n`."""
    return lambda cmd: starts(cmd, "gh", "pr", "view", f"https://github.com/o/app/pull/{n}")


class ResumeDuringTheEnd(unittest.TestCase):
    def test_ctrl_c_mid_the_night_fixs_ci_wait_starts_the_fix_again_with_a_new_pr(self):
        uncut = night_v2(self, tickets=TICKETS, team=Team(review=[FOUND]))
        team = Team(review=[FOUND])
        resumed = cut_and_resume(self, views(103), team=team)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(resumed.fake.kinds().count("night-review"), 1)
        self.assertEqual([a.kind for a in resumed.asked], ["night-fix", "ticket-review"])
        old, new = fixes(resumed)
        self.assertEqual((old["state"], old["merged"]), ("CLOSED", None))
        self.assertIn("starts this again from scratch", old["comments"][0])
        self.assertIsNotNone(new["merged"])
        self.assertEqual(len([p for p in resumed.world.prs.values() if p["head"] == NIGHT]), 1)
        self.assertEqual(costless(resumed.report), costless(uncut.report))

    def test_a_night_fix_pushed_but_with_no_pr_yet_starts_again(self):
        hit = lambda cmd: starts(cmd, "gh", "pr", "create", "--head", "review-fix/2026-12-21")  # noqa: E731
        resumed = cut_and_resume(self, hit, cut=Crash, team=Team(review=[FOUND]))
        self.assertEqual(resumed.code, 0, resumed.report)
        (fix_pr,) = fixes(resumed)
        self.assertIsNotNone(fix_pr["merged"])

    def test_a_night_fix_merged_as_the_night_was_cut_is_done(self):
        team = Team(review=[FOUND])
        merge = lambda cmd: starts(cmd, "gh", "pr", "merge", "https://github.com/o/app/pull/103")  # noqa: E731
        resumed = cut_and_resume(self, merge, cut=Crash, after=True, team=team)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual([a.kind for a in resumed.asked], [])
        self.assertEqual(len(fixes(resumed)), 1)
        self.assertIn("The night fix merged: https://github.com/o/app/pull/103", resumed.report)

    def test_a_night_resumed_twice_ends_as_the_uncut_one(self):  # #600
        uncut = night_v2(self, tickets=TICKETS, team=Team(review=[FOUND]))
        cut = lambda w, t, fake: fake.cut(before_ticket(2))  # noqa: E731
        first = night_v2(self, tickets=TICKETS, team=Team(review=[FOUND]), setup=cut)
        merge = lambda cmd: starts(cmd, "gh", "pr", "merge", "https://github.com/o/app/pull/103")  # noqa: E731
        first.fake.cut(merge, Crash, after=True)
        self.assertIsNone(start_again(first, resume=True).code)
        resumed = start_again(first, resume=True)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(resumed.asked, [])  # the fix merged as the second run was cut
        self.assertEqual(len(fixes(resumed)), 1)
        self.assertEqual(costless(resumed.report), costless(uncut.report))

    def test_someones_commit_on_the_night_fixs_branch_stays(self):
        theirs = []

        def between(world):
            root = world.origin.path.parent
            theirs.append(pushed_by_someone(root, "review-fix/2026-12-21"))

        team = Team(review=[FOUND])
        resumed = cut_and_resume(self, views(103), team=team, between=between)
        self.assertEqual(resumed.world.origin.sha("review-fix/2026-12-21"), theirs[0])
        self.assertEqual([a.kind for a in resumed.asked], [])
        (fix_pr,) = fixes(resumed)
        self.assertEqual((fix_pr["state"], fix_pr["merged"]), ("OPEN", None))
        said = "No: the night fix stopped: review-fix/2026-12-21 is on origin at "
        self.assertIn(said + theirs[0][:7], resumed.report)

    def test_a_ci_fix_of_the_night_pr_cut_off_starts_again_within_the_same_tries(self):
        def red(world):
            world.when(f"pr create --head {NIGHT}", lambda: world.red.update(test=3))

        resumed = cut_and_resume(self, views(104), team=Team(), setup=red)
        self.assertEqual(resumed.code, 0, resumed.report)
        old, new = fixes(resumed)
        self.assertEqual({old["head"], new["head"]}, {"review-fix/2026-12-21-ci-1"})
        self.assertEqual((old["state"], old["merged"]), ("CLOSED", None))
        self.assertIsNotNone(new["merged"])

    def test_a_finding_the_night_fix_left_before_the_cut_is_still_no_yes(self):
        team = leaving(Team(review=[FOUND, GAP]), {"finding": 2, "why": "yours to decide"})
        resumed = cut_and_resume(self, views(103), team=team)
        self.assertIn(f"\nNo: a finding left unfixed needs your decision: {GAP}.\n", resumed.report)
        self.assertEqual(resumed.report.count("Left unfixed"), 1)

    def test_ctrl_c_mid_the_night_prs_ci_wait_waits_again_and_opens_no_second_pr(self):
        uncut = night_v2(self, tickets=TICKETS, team=Team())
        team = Team()
        resumed = cut_and_resume(self, views(103), team=team)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(resumed.asked, [])  # the night review isn't run again
        (pr,) = [p for p in resumed.world.prs.values() if p["head"] == NIGHT]
        self.assertEqual(len(resumed.world.sent(f"pr create --head {NIGHT}")), 1)
        self.assertEqual(pr["body"], signed(resumed.report))
        self.assertEqual(resumed.report, uncut.report)

    def test_a_crash_in_the_night_review_runs_it_again(self):
        team = Team(review=[FOUND])
        hit = lambda cmd: cmd[0] == "claude" and "/night-flow:review " in " ".join(cmd)  # noqa: E731
        resumed = cut_and_resume(self, hit, team=team)
        self.assertEqual(resumed.code, 0, resumed.report)
        self.assertEqual(
            [a.kind for a in resumed.asked], ["night-review", "night-fix", "ticket-review"]
        )


def merged_long_ago(world, head):
    """A PR from `head` into the night branch that merged long ago, its branch gone from origin
    as GitHub deletes it: an earlier night's of the same name."""
    world.prs[90] = {
        "number": 90, "head": head, "base": NIGHT, "state": "MERGED", "reads": 0,
        "merged_at": 0, "merged": ("0" * 40, 1), "closed": None, "fork": False, "draft": False,
        "seen": {}, "comments": [], "labels": [], "title": "old", "body": "",
    }  # fmt: skip


class AnOldMergedFixOfTheSameName(unittest.TestCase):
    """A merged PR from the night fix's branch name is the night's own only on a resume: a night
    that isn't one still runs its fix (#600)."""

    def test_a_fresh_night_still_runs_its_fix(self):
        setup = lambda world, top, fake: merged_long_ago(world, "review-fix/2026-12-21")  # noqa: E731
        night = night_v2(self, team=Team(review=[FOUND]), setup=setup)
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual(night.fake.kinds().count("night-fix"), 1)
        (_, new) = sorted(fixes(night), key=lambda p: p["number"])
        self.assertIsNotNone(new["merged"])
        self.assertIn(f"The night fix merged: {night.world.url(new['number'])}", night.report)

    def test_a_review_on_a_reused_again_branch_still_runs_its_fix(self):
        night = night_v2(self)
        merged_long_ago(night.world, "review-fix/2026-12-21-again-1")
        night.fake.team = Team([FOUND])
        ended = len(night.fake.asked)
        code, out, _ = run(night.gate, night.home, "review")
        self.assertEqual(code, 0, out)
        self.assertEqual(night.fake.kinds()[ended:], ["night-review", "night-fix", "ticket-review"])
        (_, new) = sorted(fixes(night), key=lambda p: p["number"])
        self.assertEqual(new["head"], "review-fix/2026-12-21-again-1")
        self.assertIsNotNone(new["merged"])


if __name__ == "__main__":
    unittest.main()
