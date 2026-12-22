"""The new code's five start checks: each one failing stops the night before any agent runs,
with that check's words, and the night opens no branch."""

import unittest

from fake_outside import night_v2, ticket_prs

SIGNED_OUT = "You are not logged into any GitHub hosts. To log in, run: gh auth login"


def gh_signed_out(world, top, fake):
    world.fail("auth status", SIGNED_OUT, times=None)


def claude_signed_out(world, top, fake):
    fake.signed_in = False


def origin_elsewhere(world, top, fake):
    world.origin_name = "someone/app"


def default_red(world, top, fake):
    world.default_checks = [{"name": "lint", "status": "completed", "conclusion": "failure"}]


def label_missing(world, top, fake):
    del world.labels["night-flow:stopped"]


def many_labels(world, top, fake):
    """250 other labels, which GitHub lists before the night's two."""
    world.labels = {**{f"area {k}": "" for k in range(250)}, **world.labels}


def many_labels_one_missing(world, top, fake):
    many_labels(world, top, fake)
    label_missing(world, top, fake)


class EachCheckStopsTheNight(unittest.TestCase):
    def stops_with(self, setup, words):
        night = night_v2(self, setup=setup)
        self.assertEqual(night.code, 1)
        self.assertEqual(night.fake.asked, [])
        self.assertEqual(night.world.prs, {})
        self.assertIsNone(night.world.origin.sha("night/2026-12-21"))
        self.assertIn(words, "\n".join(night.lines))

    def test_gh_signed_out(self):
        self.stops_with(gh_signed_out, SIGNED_OUT)

    def test_claude_signed_out(self):
        self.stops_with(claude_signed_out, "claude isn't signed in")

    def test_origin_is_not_ghs_repo(self):
        self.stops_with(origin_elsewhere, "origin is someone/app, but gh opens PRs in o/app")

    def test_default_branch_already_red(self):
        self.stops_with(default_red, "main is already red on its latest commit: lint (failure)")

    def test_a_label_of_the_night_missing(self):
        self.stops_with(label_missing, "the night's labels are missing: night-flow:stopped")

    def test_a_label_of_the_night_missing_among_more_than_200(self):
        self.stops_with(
            many_labels_one_missing, "the night's labels are missing: night-flow:stopped;"
        )


class ChecksPass(unittest.TestCase):
    def test_the_nights_labels_come_after_more_than_200_others(self):
        night = night_v2(self, setup=many_labels)
        self.assertEqual(night.code, 0, night.lines)
        self.assertEqual(len(ticket_prs(night.world)), 1)

    def test_a_cancelled_check_on_the_default_branch_is_not_red(self):
        def cancelled(world, top, fake):
            world.default_checks = [{"name": "lint", "conclusion": "cancelled"}]

        self.assertEqual(night_v2(self, setup=cancelled).code, 0)

    def test_a_second_night_the_same_day_gets_its_own_branch(self):
        def earlier(world, top, fake):
            world.origin.git("branch", "night/2026-12-21", "main")

        night = night_v2(self, setup=earlier)
        self.assertEqual(night.code, 0)
        (pr,) = ticket_prs(night.world)
        self.assertEqual(pr["base"], "night/2026-12-21-2")


if __name__ == "__main__":
    unittest.main()
