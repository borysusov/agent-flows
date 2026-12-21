"""The new code's CI wait: no merge before at least one check reported on the PR's head and
while a workflow run on that head is still going; the merge names that exact head."""

import unittest
from unittest import mock

from fake_outside import night_v2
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

    def test_the_merge_names_the_pushed_head(self):
        seen = {}
        night = night_v2(self, setup=lambda world, top, fake: at_merge(world, seen))
        (pr,) = night.world.prs.values()
        self.assertEqual(seen["sha"], pr["merged"][0])


class CiStops(unittest.TestCase):
    def test_red_ci_stops_the_ticket_with_the_failed_checks_name(self):
        def red(world, top, fake):
            world.red = {"test": 1}

        night = night_v2(self, setup=red)
        self.assertEqual(night.code, 1)
        (pr,) = night.world.prs.values()
        self.assertIsNone(pr["merged"])
        self.assertIn("stopped: CI is red on", night.report)
        self.assertIn("test", night.report)

    def test_checks_that_never_finish_stop_the_ticket_at_the_limit(self):
        def never(world, top, fake):
            world.running = 10**6

        with mock.patch.object(change, "CI_LIMIT", 5 * change.POLL):
            night = night_v2(self, setup=never)
        self.assertEqual(night.code, 1)
        self.assertIn("didn't finish", night.report)


if __name__ == "__main__":
    unittest.main()
