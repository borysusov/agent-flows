"""The new code's CI wait: no merge before at least one check reported on the PR's head and
while a workflow run on that head is still going; the merge names that exact head."""

import unittest
from unittest import mock

import fake_faults as ff
from fake_outside import night_v2, ticket_prs
from fake_world import flag
from nf import change


def at_merge(world, seen):
    """At the merge, keep the head the merge names and the state of its runs on GitHub."""

    def look():
        (args,) = world.sent("pr merge")
        sha = flag(args, "--match-head-commit")
        seen["sha"] = sha
        seen["runs"] = [world.status(r) for (h, _), r in world.runs.items() if h == sha]
        seen["going"] = world.runs_of(f"repos/o/app/actions/runs?head_sha={sha}")

    world.when("pr merge", look)


class NoEarlyMerge(unittest.TestCase):
    def test_no_merge_before_a_check_reported(self):
        seen = {}

        def late_checks(world, top, fake):
            world.lag = {"checks": 4}
            at_merge(world, seen)

        night = night_v2(self, setup=late_checks)
        self.assertEqual(night.code, 0)
        self.assertTrue(seen["runs"])
        self.assertEqual(set(seen["runs"]), {"COMPLETED"})

    def test_no_merge_while_a_run_on_the_head_is_still_going(self):
        seen, looks = {}, []

        def another_run(world, top, fake):
            runs_of = world.runs_of

            def with_deploy(path):
                looks.append(path)
                found = runs_of(path)
                going = [{"id": 99, "name": "deploy", "status": "in_progress"}]
                return {"workflow_runs": found["workflow_runs"] + going * (len(looks) < 4)}

            world.runs_of = with_deploy
            at_merge(world, seen)

        night = night_v2(self, setup=another_run)
        self.assertEqual(night.code, 0)
        self.assertGreaterEqual(len(looks), 4)
        self.assertEqual([r["status"] for r in seen["going"]["workflow_runs"]], ["completed"])

    def test_a_deploy_that_waits_for_an_approval_holds_no_merge(self):
        def deploys(world, top, fake):
            runs_of, rollup = world.runs_of, world.rollup
            deploy = {"__typename": "CheckRun", "name": "deploy", "status": "WAITING"}
            run = {"id": 99, "name": "deploy", "status": "waiting"}
            world.runs_of = lambda path: {"workflow_runs": [*runs_of(path)["workflow_runs"], run]}
            world.rollup = lambda p, head: [*rollup(p, head), deploy]

        night = night_v2(self, setup=deploys)
        self.assertEqual(night.code, 0, night.report)
        self.assertLess(night.clock.now(), 10 * 60)

    def test_the_merge_names_the_pushed_head(self):
        seen = {}
        night = night_v2(self, setup=lambda world, top, fake: at_merge(world, seen))
        (pr,) = ticket_prs(night.world)
        self.assertEqual(seen["sha"], pr["merged"][0])


class CiStops(unittest.TestCase):
    def test_checks_that_never_finish_stop_the_ticket_at_the_limit(self):
        def never(world, top, fake):
            world.running = 10**6

        with mock.patch.object(change, "CI_LIMIT", 5 * change.POLL):
            night = night_v2(self, setup=never)
        self.assertEqual(night.code, 1)
        self.assertIn("didn't finish", night.report)


class NoCheckEver(unittest.TestCase):
    def test_a_repo_with_no_ci_on_prs_stops_the_night_at_the_second_ticket_within_minutes(self):
        def no_ci(world, top, fake):
            world.ci = []

        night = night_v2(self, tickets=(1, 2, 3), setup=no_ci)
        self.assertEqual(night.code, 1)
        self.assertIn(
            "The night stopped: two tickets in a row stopped with: no check", night.report
        )
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night.report)
        self.assertLessEqual(night.clock.now(), 2 * 6 * 60)

    def test_a_run_that_waits_long_for_a_runner_gets_the_whole_ci_wait(self):
        def queued(world, top, fake):
            """GitHub lists a head's run at once, queued; its checks show 20 minutes later."""
            world.lag, since = {"checks": 40}, {}

            def runs_of(path):
                waited = fake.clock.now() - since.setdefault(path, fake.clock.now())
                return {"workflow_runs": [{"id": 1, "status": "queued"}] * (waited < 1200)}

            world.runs_of = runs_of

        night = night_v2(self, setup=queued)
        self.assertEqual(night.code, 0, night.report)
        self.assertGreater(night.clock.now(), 20 * 60)

    def test_a_github_outage_during_the_wait_does_not_count_as_no_check(self):
        def down(world, top, fake):
            world.lag = {"checks": 6}
            world.fail("pr view", ff.BAD_GATEWAY, seconds=900, skip=1)

        night = night_v2(self, setup=down)
        self.assertEqual(night.code, 0, night.report)
        self.assertGreaterEqual(night.clock.now(), 900)


if __name__ == "__main__":
    unittest.main()
