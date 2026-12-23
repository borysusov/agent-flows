"""The new code's CI wait: no merge before at least one check reported on the PR's head and
while a workflow run on that head is still going; the merge names that exact head."""

import types
import unittest
from unittest import mock

import fake_faults as ff
from fake_night import world_of
from fake_outside import FakeOutside, night_v2, ticket_prs
from fake_world import flag
from nf import change, events, github, outside, repo
from test_v2_end import FOUND, Team, fixes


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


class NoVerdict(unittest.TestCase):
    """A skipped or a neutral check says neither passed nor failed: alone, it is no CI."""

    def test_tickets_whose_checks_were_all_skipped_stop_the_night_unmerged(self):
        def skips(world, top, fake):
            world.ci, world.concludes = ["test", "lint"], {"test": "SKIPPED", "lint": "SKIPPED"}

        night = night_v2(self, tickets=(1, 2, 3), setup=skips)
        self.assertEqual(night.code, 1)
        self.assertEqual([p["merged"] for p in ticket_prs(night.world)], [None, None])
        self.assertIn(
            "The night stopped: two tickets in a row stopped with: no check passed or failed on "
            "the PR in 5 minutes (a skipped or neutral one says neither)",
            night.report,
        )
        self.assertIn("- #3 Ticket 3: not started: the night stopped", night.report)
        self.assertLessEqual(night.clock.now(), 2 * 6 * 60)

    def test_a_night_fix_whose_check_was_skipped_does_not_merge(self):
        def setup(world, top, fake):
            skips = lambda: world.concludes.update(test="SKIPPED")  # noqa: E731
            world.when("pr create --head review-fix/", skips)

        night = night_v2(self, team=Team([FOUND]), setup=setup)
        (fix,) = fixes(night)
        self.assertIsNone(fix["merged"])
        self.assertIn("the night fix stopped: no check passed or failed", night.report)

    def test_a_night_pr_whose_check_was_skipped_is_not_green(self):
        def setup(world, top, fake):
            skips = lambda: world.concludes.update(test="SKIPPED")  # noqa: E731
            world.when("pr create --head night/", skips)

        night = night_v2(self, setup=setup)
        self.assertEqual(night.code, 1)
        self.assertIsNotNone(ticket_prs(night.world)[0]["merged"])
        self.assertIn(
            "No: CI on the night PR stopped: no check passed or failed on the PR", night.report
        )


def late(world, red):
    """CI on every push, green on each head before its PR shows it, and a check of the PR's own
    that shows a look later and whose next `red` runs fail."""
    world.pushed, world.lag, world.red = ["build"], {"checks": 1}, {"test": red}


class ThePrsOwnChecks(unittest.TestCase):
    """GitHub lists checks per commit, so a finished push check shows on a PR before the PR's own
    CI has started."""

    def test_a_ticket_whose_own_check_shows_late_and_fails_does_not_merge(self):
        night = night_v2(self, setup=lambda world, top, fake: late(world, red=99))
        self.assertEqual(night.code, 1)
        self.assertIn("CI is still red", night.report)
        self.assertIsNone(ticket_prs(night.world)[0]["merged"])

    def test_the_night_pr_whose_own_check_shows_late_and_fails_is_red(self):
        def setup(world, top, fake):
            world.when("pr create --head night/", lambda: late(world, red=99))

        night = night_v2(self, setup=setup)
        self.assertEqual(night.code, 1)
        self.assertIsNotNone(ticket_prs(night.world)[0]["merged"])
        self.assertIn("No: CI on the night PR stopped: CI is still red", night.report)


class OnePr(unittest.TestCase):
    """CI's word on one open PR, as a ticket's landing and the night PR both get it."""

    def setUp(self):
        root, self.top, self.world = world_of(self, ())
        self.fake = FakeOutside(self.world)
        self.clock = self.fake.clock
        gate = outside.Outside(self.fake, now=self.clock.now, sleep=self.clock.sleep)
        hub = github.GitHub(gate)
        hub.repo = self.world.repo
        self.night = types.SimpleNamespace(
            outside=gate,
            github=hub,
            repo=repo.Repo(gate, self.top),
            events=events.Events(root, say=lambda line: None),
        )
        self.change = change.Change(1, self.top, "ticket/1", "main", "t1", "", "")
        self.push("one")
        self.pr = hub.find_or_open_pr("ticket/1", "main", "t1", "")

    def push(self, words):
        git = self.night.repo.git
        git("commit", "-q", "--allow-empty", "-m", words)
        git("push", "-q", "origin", "HEAD:refs/heads/ticket/1")
        self.sha = git("rev-parse", "HEAD")

    def red(self):
        """The names of the checks that failed on the PR's head, and the seconds that took."""
        since = self.clock.now()
        _, red = change.checked(self.night, self.change, self.pr, self.sha)
        return [c["name"] for c in red], self.clock.now() - since


class ItsOwnChecks(OnePr):
    def test_a_head_pushed_later_waits_for_its_own_check_too(self):
        late(self.world, red=0)
        self.assertEqual(self.red()[0], [])
        self.push("two")
        self.world.red = {"test": 99}
        self.assertEqual(self.red()[0], ["test"])

    def test_a_skipped_run_of_the_pr_does_not_stand_for_its_other_runs(self):
        """A skipped run ends the second it starts, maybe before GitHub lists the others."""
        late(self.world, red=99)
        runs_of = self.world.runs_of
        run = {"id": 99, "event": "pull_request", "status": "completed", "conclusion": "skipped"}
        self.world.runs_of = lambda path: {"workflow_runs": [run, *runs_of(path)["workflow_runs"]]}
        self.assertEqual(self.red()[0], ["test"])

    def test_a_run_that_came_and_failed_during_one_look_is_seen(self):
        """A look is two reads, and an outage can put an hour between them."""
        late(self.world, red=99)
        self.world.lag = {"checks": 10**6}

        def came():
            (p,) = self.world.prs.values()
            self.world.lag, self.world.running = {}, 0
            self.world.run_of(p, self.sha, "test")

        self.world.when("api repos/o/app/actions/runs", came)
        self.assertEqual(self.red()[0], ["test"])

    def test_an_outage_does_not_count_as_waiting_for_the_prs_own_check(self):
        late(self.world, red=99)
        self.world.lag = {"checks": 2}
        self.world.fail("pr view", ff.BAD_GATEWAY, seconds=900, skip=1)
        self.assertEqual(self.red()[0], ["test"])


class SkippedChecks(OnePr):
    def test_beside_a_check_that_passed_they_hold_nothing(self):
        self.world.ci = ["test", "deploy", "advice"]
        self.world.concludes = {"deploy": "SKIPPED", "advice": "NEUTRAL"}
        self.assertEqual(self.red(), ([], 60))

    def test_beside_a_check_that_failed_the_pr_is_red(self):
        self.world.ci, self.world.concludes = ["test", "deploy"], {"deploy": "SKIPPED"}
        self.world.red = {"test": 99}
        self.assertEqual(self.red()[0], ["test"])

    def test_neutral_alone_is_no_check_either(self):
        self.world.concludes = {"test": "NEUTRAL"}
        with self.assertRaises(outside.Stop) as stop:
            self.red()
        self.assertIn("no check passed or failed", stop.exception.words)

    def test_a_check_that_shows_long_after_a_skipped_one_is_waited_for(self):
        self.world.pushed, self.world.concludes = ["deploy"], {"deploy": "SKIPPED"}
        self.world.lag, self.world.red = {"checks": 6}, {"test": 99}
        self.assertEqual(self.red()[0], ["test"])


class NoRunOfItsOwn(OnePr):
    """A repo whose CI never runs for a PR itself still gets its answer, after a minute."""

    def test_ci_only_on_push(self):
        self.world.ci, self.world.pushed = [], ["build"]
        self.assertEqual(self.red(), ([], 60))

    def test_ci_of_another_app(self):
        self.world.ci, self.world.statuses = [], {"circle": 0}
        self.assertEqual(self.red(), ([], 60))

    def test_a_pr_whose_own_run_finished_before_a_resume_waits_no_more(self):
        self.world.pushed = ["build"]
        self.red()
        self.assertEqual(self.red(), ([], 0))


if __name__ == "__main__":
    unittest.main()
