"""The one failure rule over a whole night on the fake GitHub: outages that end
and ones that don't, writes that land and error, rate and usage limits, a hung call, and Ctrl+C
mid-merge before a new start. The waits run on the night's fake clock."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import fake_faults as ff
from fake_night import world_of
from fake_outside import FakeOutside, Stalled, night_v2, refused, ticket_prs
from fake_team import FakeTeam
from fake_world import GhError
from nf import night, outside

HOUR = 60 * 60
BLOCKED = {"status": "blocked", "message": "the ticket says two things"}


def from_the_first_ticket(match, error, **kw):
    """A setup: the fault starts as the night reads its first ticket, after its start checks."""

    def setup(world, top, fake):
        world.when("issue view", lambda: world.fail(match, error, **kw))

    return setup


def events(night_run):
    path = night_run.folder / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def merged_once(test, night_run):
    test.assertEqual(night_run.code, 0, night_run.report)
    (pr,) = ticket_prs(night_run.world)
    test.assertIsNotNone(pr["merged"])
    test.assertIn("- #1 Ticket 1: merged", night_run.report)
    return pr


class OutagesThatEnd(unittest.TestCase):
    def test_an_outage_that_ends_is_waited_out_with_growing_pauses_and_the_ticket_merges(self):
        night_run = night_v2(self, setup=from_the_first_ticket("any", ff.BAD_GATEWAY, seconds=1200))
        merged_once(self, night_run)
        self.assertEqual(night_run.clock.slept[:4], [30, 60, 120, 300])
        waits = [e for e in events(night_run) if e["event"] == "waiting"]
        self.assertTrue(waits)
        self.assertEqual(waits[0]["words"], ff.BAD_GATEWAY)

    def test_a_writes_only_outage_is_waited_out_and_nothing_is_doubled(self):
        setup = lambda world, top, fake: world.when(  # noqa: E731
            "pr create", lambda: world.fail("write", ff.BAD_GATEWAY, seconds=1200)
        )
        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertGreaterEqual(sum(night_run.clock.slept), 1200)

    def test_a_secondary_rate_limit_is_waited_out(self):
        night_run = night_v2(
            self, setup=from_the_first_ticket("any", ff.SECONDARY_LIMIT, seconds=300)
        )
        merged_once(self, night_run)
        self.assertEqual(night_run.clock.slept[:3], [30, 60, 120])

    def test_a_github_rate_limit_waits_for_the_reset_github_states(self):
        def setup(world, top, fake):
            used = {"resources": {"core": {"remaining": 0, "reset": 2 * HOUR}}}
            world.fail("issue view", "HTTP 403: API rate limit exceeded")
            world.rate_limit = lambda: used

        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertIn(2 * HOUR + outside.MARGIN, night_run.clock.slept)

    def test_a_hung_call_fails_and_is_tried_again(self):
        def setup(world, top, fake):
            world.hang_cap = 0
            world.fail("pr view", ff.HANG, times=2)

        merged_once(self, night_v2(self, setup=setup))

    def test_a_usage_limit_waits_for_the_reset_claude_states_then_runs_the_agent(self):
        def setup(world, top, fake):
            refused = {
                "is_error": True,
                "api_error_params": {"rate_limit_info": {"resetsAt": 3 * HOUR}},
            }
            fake.refusals.append((1, json.dumps(refused)))

        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertEqual(night_run.clock.slept[0], 3 * HOUR + outside.MARGIN)
        self.assertEqual(night_run.fake.asked[0].kind, "tests")

    def test_an_agent_run_that_spent_money_and_failed_is_not_run_again(self):
        def setup(world, top, fake):
            fake.refusals.append((1, json.dumps({"is_error": True, "total_cost_usd": 5.01})))

        night_run = night_v2(self, setup=setup)
        self.assertEqual(night_run.code, 1)
        self.assertEqual((night_run.fake.asked, night_run.clock.slept), ([], []))
        self.assertIn("- #1 Ticket 1: stopped:", night_run.report)


class WritesThatLandAndError(unittest.TestCase):
    def test_a_pr_create_that_lands_and_errors_is_not_sent_again(self):
        setup = lambda world, top, fake: world.fail("pr create", ff.BAD_GATEWAY, lands=True)  # noqa: E731
        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertEqual(len(night_run.world.sent("pr create --head ticket/1")), 1)

    def test_a_merge_that_lands_and_errors_is_merged_once_and_reported_merged(self):
        setup = lambda world, top, fake: world.fail("pr merge", ff.BAD_GATEWAY, lands=True)  # noqa: E731
        night_run = night_v2(self, setup=setup)
        pr = merged_once(self, night_run)
        self.assertEqual(len(night_run.world.sent("pr merge")), 1)
        self.assertEqual(pr["comments"], [])

    def test_a_stop_comment_that_lands_and_errors_is_not_doubled(self):
        def setup(world, top, fake):
            world.fail("issue comment", ff.BAD_GATEWAY, lands=True)

        night_run = night_v2(self, team=FakeTeam(fails={"tests": BLOCKED}), setup=setup)
        self.assertEqual(night_run.code, 1)
        self.assertEqual(len(night_run.world.issues[1]["comments"]), 1)
        self.assertIn("night-flow:stopped", [x for x, _ in night_run.world.issues[1]["labels"]])

    def test_a_push_that_lands_and_errors_is_not_sent_again(self):
        def setup(world, top, fake):
            fake.fail(
                "git push -q --force-with-lease=refs/heads/ticket/1: origin",
                "fatal: the remote end hung up",
                lands=True,
            )

        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertEqual(night_run.fake.faults[0].seen, 1)


class OutagesThatDontEnd(unittest.TestCase):
    def test_an_outage_longer_than_the_window_stops_tickets_one_by_one_then_the_night(self):
        setup = from_the_first_ticket("any", ff.BAD_GATEWAY, times=None)
        night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.assertEqual(night_run.code, 1)
        self.assertIn(f"- #1 Ticket 1: stopped: {ff.BAD_GATEWAY}", night_run.report)
        self.assertIn(f"- #2 Ticket 2: stopped: {ff.BAD_GATEWAY}", night_run.report)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night_run.report)
        self.assertIn(
            f"The night stopped: two tickets in a row stopped with: {ff.BAD_GATEWAY}",
            night_run.report,
        )
        self.assertEqual(night_run.fake.asked, [])
        self.assertIn("not marked", [e["event"] for e in events(night_run)])

    def test_a_failure_after_the_merge_does_not_mark_a_merged_ticket_stopped(self):
        def setup(world, top, fake):
            fake.fail("git worktree remove", "fatal: cannot remove the worktree", times=None)

        night_run = night_v2(self, setup=setup)
        pr = merged_once(self, night_run)
        self.assertEqual(pr["comments"], [])
        self.assertNotIn("night-flow:stopped", [x for x, _ in night_run.world.issues[1]["labels"]])


# what gh 2.103 prints for a token GitHub refuses: on stderr, and `gh api`'s answer
BAD_TOKEN = (
    "HTTP 401: Bad credentials (https://api.github.com/graphql)\n"
    "Try authenticating with:  gh auth login -h github.com"
)
BAD_TOKEN_API = '{"message": "Bad credentials", "status": "401"}'


class FailuresWaitingCantFix(unittest.TestCase):
    def stops_soon(self, night_run, words, within=5 * 60):
        """The night stopped at its second ticket for `words`, before `within` seconds."""
        self.assertEqual(night_run.code, 1)
        self.assertLess(night_run.clock.now(), within)
        stop = f"The night stopped: two tickets in a row stopped with: {words}"
        self.assertIn(stop, night_run.report)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night_run.report)

    def refusing(self, *answer, **more):
        def setup(world, top, fake):
            fake.refuse = lambda: refused(*answer, **more)

        return setup

    def test_signed_out_of_claude_stops_the_night_and_says_to_sign_in(self):
        def setup(world, top, fake):
            world.when("issue view", lambda: setattr(fake, "signed_in", False))

        night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.stops_soon(night_run, "Not logged in · Please run /login")

    def test_a_4xx_from_claude_is_not_waited_on(self):
        setup = self.refusing("Credit balance is too low", 400)
        night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.stops_soon(night_run, "Credit balance is too low")

    def test_a_token_github_refuses_is_not_waited_on(self):
        def signed_out():
            raise GhError(BAD_TOKEN, BAD_TOKEN_API)

        def setup(world, top, fake):
            other = lambda args: args[1] != "rate_limit"  # noqa: E731
            world.rate_limit = signed_out
            world.when("issue view", lambda: world.fail(other, BAD_TOKEN, times=None))

        night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.stops_soon(night_run, BAD_TOKEN.split("\n")[0])

    def test_claude_down_is_waited_out(self):
        for status, words in ((529, "Overloaded"), (429, "Rate limited"), (None, "No connection")):
            with self.subTest(status=status):

                def setup(world, top, fake, answer=(words, status)):
                    fake.refusals += [refused(*answer) for _ in range(6)]

                night_run = night_v2(self, setup=setup)
                merged_once(self, night_run)
                self.assertEqual(night_run.clock.slept[:6], [30, 60, 120, 300, 600, 600])

    def test_a_stated_reset_is_waited_for_whatever_the_status(self):
        def setup(world, top, fake):
            limit = {"rate_limit_info": {"resetsAt": 3 * HOUR}}
            fake.refusals.append(refused("You've hit your limit", 403, api_error_params=limit))

        night_run = night_v2(self, setup=setup)
        merged_once(self, night_run)
        self.assertEqual(night_run.clock.slept[0], 3 * HOUR + outside.MARGIN)

    def test_a_call_that_fails_with_another_id_each_time_stops_the_night_at_the_second(self):
        ids = iter(range(100, 10**6))

        def setup(world, top, fake):
            fake.refuse = lambda: refused(f"API Error: 500 (request req_01{next(ids)}x)", 500)

        night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
        self.assertIn("The night stopped: two tickets in a row", night_run.report)
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night_run.report)

    def test_what_a_failed_run_said_is_its_message_not_its_whole_answer(self):
        def setup(world, top, fake):
            _, out = refused(None, errors=["Reached maximum budget ($0.1)"])
            fake.refusals.append((1, json.dumps({**json.loads(out), "total_cost_usd": 0.1})))

        night_run = night_v2(self, setup=setup)
        self.assertIn("- #1 Ticket 1: stopped: Reached maximum budget ($0.1)\n", night_run.report)


class OverBudget(unittest.TestCase):
    def test_two_tickets_in_a_row_over_budget_stop_only_themselves(self):
        for code in (1, 0):

            def setup(world, top, fake, code=code):
                words = {"result": None, "errors": ["Reached maximum budget ($5)"]}
                out = {"type": "result", "subtype": "error_max_budget_usd", "is_error": True}
                spent = json.dumps({**out, **words, "total_cost_usd": 5.01})
                fake.refusals += [(code, spent)] * 2

            with self.subTest(exit=code):
                night_run = night_v2(self, tickets=(1, 2, 3), setup=setup)
                for n in (1, 2):
                    stop = f"- #{n} Ticket {n}: stopped: Reached maximum budget ($5)"
                    self.assertIn(stop, night_run.report)
                self.assertIn("- #3 Ticket 3: merged", night_run.report)
                cost = float(night_run.report.split("Cost: $")[1].split()[0])
                self.assertGreater(cost, 10.02)  # what the two spent, and the third's


class Stalls(FakeTeam):
    """The FakeTeam, whose agents of `kind` never answer."""

    def __init__(self, kind):
        super().__init__()
        self.kind = kind

    def job(self, asked):
        if asked.kind == self.kind:
            raise Stalled
        return super().job(asked)


class AnAgentRunAtItsTimeLimit(unittest.TestCase):
    LIMIT = outside.LIMITS["claude"]
    WORDS = f"night-flow stopped it: no answer in {LIMIT} seconds"

    def test_it_stops_its_ticket_with_the_calls_words_and_does_not_run_again(self):
        night_run = night_v2(self, team=Stalls("build"))
        self.assertEqual([a.kind for a in night_run.fake.asked], ["tests", "build"])
        self.assertIn(f"- #1 Ticket 1: stopped: {self.WORDS}", night_run.report)
        self.assertEqual(night_run.clock.now(), self.LIMIT)  # and nothing was waited for

    def test_a_stalled_night_review_leaves_the_night_pr_to_the_owner(self):
        night_run = night_v2(self, team=Stalls("night-review"))
        self.assertEqual([a.kind for a in night_run.fake.asked][-1:], ["night-review"])
        self.assertEqual(len(night_run.fake.asked), 4)
        self.assertIn(f"No: the night review stopped: {self.WORDS}", night_run.report)

    def test_two_tickets_in_a_row_stop_the_night(self):
        night_run = night_v2(self, tickets=(1, 2, 3), team=Stalls("tests"))
        self.assertEqual([a.ticket for a in night_run.fake.asked], [1, 2])
        self.assertIn("The night stopped: two tickets in a row stopped with", night_run.report)


class CtrlC(unittest.TestCase):
    def start(self, top, home, run, clock):
        gate = outside.Outside(run, now=clock.now, sleep=clock.sleep)
        lines = []
        code = night.start(gate, top, ("2026-12-21", home), say=lines.append)
        return code, lines

    def test_ctrl_c_mid_merge_then_a_new_start_never_merges_or_comments_twice(self):
        _, top, world = world_of(self, (1,))
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        fake = FakeOutside(world)

        def ctrl_c_after_the_merge(cmd, **kw):
            r = fake(cmd, **kw)
            if cmd[:3] == ["gh", "pr", "merge"]:
                raise KeyboardInterrupt
            return r

        code, _ = self.start(top, home, ctrl_c_after_the_merge, fake.clock)
        self.assertEqual(code, 130)
        first = sorted((home / ".night-flow").glob("*/v2-*"))[-1]
        self.assertIn("The night stopped: Ctrl+C", (first / "report.md").read_text())

        self.start(top, home, fake, fake.clock)
        (pr,) = world.prs.values()
        self.assertIsNotNone(pr["merged"])
        self.assertEqual(len(world.sent("pr merge")), 1)
        self.assertEqual((pr["comments"], world.issues[1]["comments"]), ([], []))
        second = sorted((home / ".night-flow").glob("*/v2-*"))[-1]
        self.assertNotEqual(second, first)
        self.assertIn(
            "- #1 Ticket 1: not started: ticket/1 is on origin from the night 2026-12-21, which",
            (second / "report.md").read_text(),
        )


if __name__ == "__main__":
    unittest.main()
