"""The way from a ticket's PR to its merge when GitHub isn't green at once: red CI
(a re-run, then CI fix agents within the fix budget), a PR behind or conflicting with the night
branch (a rebase, a rebase agent), and a merge GitHub refuses. Every agent commit gets a delta
review before the merge."""

import unittest

import fake_faults as ff
from fake_outside import night_v2, ticket_prs
from fake_repo import commit, git
from fake_team import DONE, FakeTeam, committed
from nf import config, outside

TRIES = config.DEFAULTS["maxFixTries"]

NIGHT = "night/2026-12-21"
CI_FILE = ".github/workflows/ci.yml"


class Kept(FakeTeam):
    """The FakeTeam, which keeps the handoff files and prompt each agent run found, in order."""

    def __init__(self):
        super().__init__()
        self.read = []

    def __call__(self, asked):
        folder = asked.worktree / ".night-flow"
        files = {p.name: p.read_text() for p in folder.iterdir()}
        self.read.append((asked.kind, files, asked.prompt))
        return super().__call__(asked)

    def kinds(self):
        return [k for k, _, _ in self.read]

    def runs(self, kind):
        return [(files, prompt) for k, files, prompt in self.read if k == kind]


def lands_on_night(top, files, msg="feat: someone else's change"):
    """Someone's commit of `files` lands on the night branch on GitHub, from a clone of their
    own beside the night's clone `top`."""
    theirs = top.parent / "someone"
    if not theirs.exists():
        git("clone", "-q", str(top.parent / "origin"), str(theirs), cwd=top.parent)
    git("fetch", "-q", "origin", cwd=theirs)
    git("checkout", "-q", "-B", NIGHT, f"origin/{NIGHT}", cwd=theirs)
    commit(theirs, files, msg)
    git("push", "-q", "origin", f"HEAD:{NIGHT}", cwd=theirs)


def pushed_by_someone(root, branch="ticket/1"):
    """Someone's commit on top of `branch`, pushed from a clone of their own beside
    the origin in `root`; its sha."""
    theirs = root / "theirs"
    git("clone", "-q", "-b", branch, str(root / "origin"), str(theirs), cwd=root)
    committed(theirs, {"src/mine.js": "// by hand\n"}, "by hand")
    git("push", "-q", "origin", f"HEAD:{branch}", cwd=theirs)
    return git("rev-parse", "HEAD", cwd=theirs)


def moves_night(files, strict=False):
    """A setup: once ticket 1's PR opens, `files` land on the night branch; `strict`: the
    night branch's rule wants a PR up to date with it."""

    def setup(world, top, fake):
        world.strict = strict
        world.when("pr create", lambda: lands_on_night(top, files))

    return setup


def merged(night):
    (pr,) = ticket_prs(night.world)
    return pr["merged"]


class RedCi(unittest.TestCase):
    def test_red_then_green_on_its_re_run_merges_with_no_fix(self):
        team = Kept()
        night = night_v2(self, team=team, setup=lambda world, top, fake: world.red.update(test=1))
        self.assertEqual(night.code, 0)
        self.assertEqual(len(night.world.sent("run rerun")), 1)
        self.assertNotIn("ci-fix", team.kinds())
        self.assertIsNotNone(merged(night))
        self.assertIn("- #1 Ticket 1: merged", night.report)

    def test_still_red_a_ci_fix_from_the_logs_gets_a_delta_review_then_merges(self):
        team = Kept()
        night = night_v2(self, team=team, setup=lambda world, top, fake: world.red.update(test=2))
        self.assertEqual(night.code, 0)
        self.assertEqual(
            team.kinds(),
            ["tests", "build", "ticket-review", "ci-fix", "ticket-review", "night-review"],
        )
        ((fix, prompt),) = team.runs("ci-fix")
        self.assertIn("expected 3, got 4", fix["ci.log"])
        self.assertIn("(test) failed", prompt)
        delta = team.runs("ticket-review")[1][0]
        self.assertIn("src/fix-1.js", delta["diff.patch"])
        self.assertNotIn("src/t1.js", delta["diff.patch"])
        self.assertIn("CI fix agent", delta["delta.md"])
        self.assertIn("fact-list.md", delta)
        files = night.world.origin.git("ls-tree", "-r", "--name-only", merged(night)[0]).stdout
        self.assertIn("src/fix-1.js", files.split())

    def test_red_after_every_ci_fix_try_stops_it_with_the_red_checks_name(self):
        team = Kept()
        night = night_v2(self, team=team, setup=lambda world, top, fake: world.red.update(test=99))
        self.assertEqual(night.code, 1)
        self.assertEqual(len(team.runs("ci-fix")), TRIES)
        self.assertEqual(len(team.runs("ticket-review")), TRIES + 1)
        self.assertIsNone(merged(night))
        (pr,) = ticket_prs(night.world)
        self.assertTrue(pr["draft"])
        self.assertIn(
            f"stopped: CI is still red on {night.world.origin.sha('ticket/1')[:7]} (test) "
            f"after {TRIES} CI fix tries",
            night.report,
        )

    def test_a_red_commit_status_with_no_actions_run_goes_straight_to_the_ci_fix(self):
        team = Kept()
        night = night_v2(
            self, team=team, setup=lambda world, top, fake: world.statuses.update(lint=1)
        )
        self.assertEqual(night.code, 0)
        self.assertEqual(night.world.sent("run rerun"), [])
        ((fix, prompt),) = team.runs("ci-fix")
        self.assertIn("## lint", fix["ci.log"])
        self.assertIn("(lint) failed", prompt)
        self.assertEqual(team.kinds()[-3:], ["ci-fix", "ticket-review", "night-review"])
        self.assertIsNotNone(merged(night))

    def test_a_ci_fix_that_changes_a_workflow_stops_it_whatever_the_review_says(self):
        class FixesCI(Kept):
            def fix(self, asked):
                committed(asked.worktree, {CI_FILE: "on: push\n"}, "fix: CI")
                return DONE

        team = FixesCI()
        night = night_v2(self, team=team, setup=lambda world, top, fake: world.red.update(test=2))
        self.assertEqual(night.code, 1)
        self.assertEqual(len(team.runs("ticket-review")), 1)
        self.assertIsNone(merged(night))
        self.assertIn(f"- #1 Ticket 1: stopped: an agent changed {CI_FILE}", night.report)


class BehindOrConflicting(unittest.TestCase):
    def test_a_pr_behind_the_night_branch_is_rebased_by_the_script_and_merges(self):
        team = Kept()
        night = night_v2(self, team=team, setup=moves_night({"README.md": "# app, theirs\n"}, True))
        self.assertEqual(night.code, 0)
        self.assertNotIn("rebase", team.kinds())
        self.assertEqual(len(team.runs("ticket-review")), 1)
        head = merged(night)[0]
        origin = night.world.origin
        files = origin.git("ls-tree", "-r", "--name-only", head).stdout.split()
        self.assertIn("src/t1.js", files)
        self.assertEqual(origin.git("show", f"{head}:README.md").stdout, "# app, theirs\n")
        self.assertIn("rebased", (night.folder / "events.jsonl").read_text())

    def test_a_conflict_goes_to_the_rebase_agent_gets_a_delta_review_and_merges(self):
        team = Kept()
        theirs = {"src/t1.js": "export const t1 = () => 'theirs'\n"}
        night = night_v2(self, team=team, setup=moves_night(theirs))
        self.assertEqual(night.code, 0)
        self.assertEqual(
            team.kinds(),
            ["tests", "build", "ticket-review", "rebase", "ticket-review", "night-review"],
        )
        ((_, prompt),) = team.runs("rebase")
        self.assertIn(f"onto origin/{NIGHT}", prompt)
        self.assertIn("src/t1.js", prompt)
        delta = team.runs("ticket-review")[1][0]
        self.assertIn("rebase agent", delta["delta.md"])
        self.assertIn("src/t1.js", delta["diff.patch"])
        facts = delta["fact-list.md"].split("## The test agent's files\n\n")[1]
        self.assertTrue(facts.startswith("- `test/t1.test.js`"))
        head = merged(night)[0]
        origin = night.world.origin
        self.assertEqual(
            origin.git("show", f"{head}:src/t1.js").stdout, "export const t1 = () => 1\n"
        )
        self.assertIn("feat: someone else's change", origin.git("log", "--format=%s", head).stdout)

    def test_behind_only_when_it_merges_is_read_from_github_rebased_and_merges(self):
        def late(world, top, fake):
            world.strict = True
            world.when("pr merge", lambda: lands_on_night(top, {"README.md": "# late\n"}))

        night = night_v2(self, setup=late)
        self.assertEqual(night.code, 0)
        self.assertEqual(len(night.world.sent("pr merge")), 2)
        self.assertIn("rebased", (night.folder / "events.jsonl").read_text())

    def test_a_night_branch_that_keeps_moving_stops_it_when_the_rebases_are_used_up(self):
        def keeps_moving(world, top, fake):
            world.strict = True
            moved = []

            def move():
                moved.append(1)
                lands_on_night(top, {f"other/{len(moved)}.md": "theirs\n"})
                world.when("pr merge", move)

            world.when("pr merge", move)

        night = night_v2(self, setup=keeps_moving)
        self.assertEqual(night.code, 1)
        self.assertIsNone(merged(night))
        self.assertEqual(len(night.world.sent("pr merge")), TRIES + 1)
        self.assertIn(f"BEHIND against {NIGHT} after {TRIES} rebase tries", night.report)

    def test_a_rebase_agent_that_is_not_done_stops_it_with_its_words(self):
        team = Kept()
        team.fails = {"rebase": {"status": "blocked", "message": "both sides rename t1"}}
        theirs = {"src/t1.js": "export const t1 = () => 'theirs'\n"}
        night = night_v2(self, team=team, setup=moves_night(theirs))
        self.assertEqual(night.code, 1)
        self.assertIsNone(merged(night))
        self.assertIn("- #1 Ticket 1: stopped: both sides rename t1", night.report)

    def test_a_rebase_agent_done_with_the_rebase_still_going_stops_it(self):
        team = Kept()
        team.rebase = lambda asked: DONE
        theirs = {"src/t1.js": "export const t1 = () => 'theirs'\n"}
        night = night_v2(self, team=team, setup=moves_night(theirs))
        self.assertEqual(len(team.runs("ticket-review")), 1)
        self.assertIn("- #1 Ticket 1: stopped: git has rebase-merge in progress", night.report)


class GitHubNotCaughtUp(unittest.TestCase):
    """GitHub works out a PR's head and whether it can merge a little after a branch moved."""

    def rebases(self, night):
        self.assertEqual(night.code, 0, night.report)
        self.assertIsNotNone(merged(night))
        return (night.folder / "events.jsonl").read_text().count('"rebased"')

    def test_a_conflict_it_still_shows_for_the_commit_before_the_push_costs_no_rebase(self):
        def setup(world, top, fake):
            moves_night({"src/t1.js": "export const t1 = () => 'theirs'\n"})(world, top, fake)
            real, last, old = world.pr_json, {}, [3]

            def late(p):
                now, before = real(p), last.get(p["number"])
                if before and before["headRefOid"] != now["headRefOid"] and old[0]:
                    old[0] -= 1
                    return before
                last[p["number"]] = now
                return now

            world.pr_json = late

        self.assertEqual(self.rebases(night_v2(self, setup=setup)), 1)

    def refused_while_unknown(self, then):
        """A night whose first merge GitHub refuses, not saying yet whether the PR can merge;
        `then(world, top)` is what moved the night branch, if anything did."""

        def setup(world, top, fake):
            world.strict = True
            real, unknown = world.merge_state, [0]

            def not_yet(p, head):
                unknown[0] -= 1
                return ("UNKNOWN", "UNKNOWN") if unknown[0] >= 0 else real(p, head)

            def moved():
                then(world, top)
                unknown[0] = 3
                world.merge_state = not_yet

            world.when("pr merge", moved)
            world.fail("pr merge", ff.NOT_MERGEABLE)

        return night_v2(self, setup=setup)

    def test_a_merge_refused_before_it_knows_the_night_branch_moved_is_rebased(self):
        then = lambda world, top: lands_on_night(top, {"README.md": "# late\n"})  # noqa: E731
        self.assertEqual(self.rebases(self.refused_while_unknown(then)), 1)

    def test_one_it_then_says_can_merge_is_merged(self):
        self.assertEqual(self.rebases(self.refused_while_unknown(lambda world, top: None)), 0)


class SomeoneElsePushes(unittest.TestCase):
    """A person's commit on a ticket's branch during the night stops the ticket at once."""

    def stopped_at_once(self, night, sha):
        self.assertEqual(night.code, 1)
        self.assertFalse([p for p in ticket_prs(night.world) if p["merged"]])
        self.assertEqual(night.world.origin.sha("ticket/1"), sha)
        said = f"- #1 Ticket 1: stopped: someone else pushed to ticket/1, now at {sha[:7]} on"
        self.assertIn(said, night.report)
        self.assertLess(night.clock.now(), 10 * 60)

    def test_while_ci_runs(self):
        theirs = []

        def setup(world, top, fake):
            world.when("pr view", lambda: theirs.append(pushed_by_someone(top.parent)))

        self.stopped_at_once(night_v2(self, setup=setup), *theirs)

    def test_as_night_flow_merges(self):
        theirs = []

        def setup(world, top, fake):
            world.when("pr merge", lambda: theirs.append(pushed_by_someone(top.parent)))

        self.stopped_at_once(night_v2(self, setup=setup), *theirs)

    def while_an_agent_works(self, fetched):
        theirs = []

        class Meanwhile(FakeTeam):
            def fix(self, asked):
                theirs.append(pushed_by_someone(self.top.parent))
                if fetched:
                    git("fetch", "-q", "origin", cwd=self.top)
                return super().fix(asked)

        def setup(world, top, fake):
            world.red.update(test=2)
            fake.team.top = top

        self.stopped_at_once(night_v2(self, team=Meanwhile(), setup=setup), *theirs)

    def test_while_an_agent_works_on_the_branch(self):
        self.while_an_agent_works(fetched=False)

    def test_and_the_owners_checkout_fetched_it(self):
        self.while_an_agent_works(fetched=True)

    def test_from_the_owners_checkout_before_night_flows_first_push(self):
        class Meanwhile(FakeTeam):
            def __call__(self, asked):
                if asked.kind == "build":
                    git("push", "-q", "origin", "HEAD:refs/heads/ticket/1", cwd=self.top)
                return super().__call__(asked)

        def setup(world, top, fake):
            fake.team.top = top

        night = night_v2(self, team=Meanwhile(), setup=setup)
        self.stopped_at_once(night, git("rev-parse", "HEAD", cwd=night.top))


class Refused(unittest.TestCase):
    def test_a_ruleset_refusal_stops_only_its_ticket_in_githubs_words_at_once(self):
        def setup(world, top, fake):  # GitHub then shows the PR blocked by the rule
            world.fail("pr merge", ff.RULESET)
            world.when("pr merge", lambda: setattr(world, "blocked", ("ticket/1",)))

        night = night_v2(self, tickets=(1, 2), setup=setup)
        self.assertEqual(night.code, 1)
        self.assertEqual(len(night.world.sent("pr merge")), 2)  # one each
        self.assertNotIn('"waiting"', (night.folder / "events.jsonl").read_text())
        first, second = sorted(ticket_prs(night.world), key=lambda p: p["number"])
        self.assertIsNone(first["merged"])
        self.assertIn("Commits must have verified signatures.", first["comments"][-1])
        self.assertIn("- #1 Ticket 1: stopped: GraphQL: Repository rule violations", night.report)
        self.assertIsNotNone(second["merged"])
        self.assertIn("- #2 Ticket 2: merged", night.report)

    def test_a_failed_merge_of_a_pr_github_still_shows_clean_is_tried_again(self):
        setup = lambda world, top, fake: world.fail("pr merge", ff.BAD_GATEWAY)  # noqa: E731
        night = night_v2(self, setup=setup)
        self.assertEqual(night.code, 0, night.report)
        self.assertIsNotNone(merged(night))
        self.assertEqual(len(night.world.sent("pr merge")), 2)
        self.assertIn('"waiting"', (night.folder / "events.jsonl").read_text())
        self.assertIn("- #1 Ticket 1: merged", night.report)

    def test_a_merge_that_keeps_failing_on_a_clean_pr_stops_after_the_window(self):
        def setup(world, top, fake):
            world.fail("pr merge", ff.SOMETHING_WENT_WRONG, times=None)

        night = night_v2(self, setup=setup)
        self.assertEqual(night.code, 1)
        self.assertEqual(len(night.world.sent("pr merge")), len(outside.PAUSES) + 1)
        self.assertIn(f"- #1 Ticket 1: stopped: {ff.SOMETHING_WENT_WRONG}", night.report)

    def test_a_branch_a_rule_blocks_stops_with_ghs_own_words_and_no_rebase(self):
        night = night_v2(
            self, setup=lambda world, top, fake: setattr(world, "blocked", ("ticket/",))
        )
        self.assertEqual(night.code, 1)
        self.assertNotIn("rebased", (night.folder / "events.jsonl").read_text())
        self.assertIn("the base branch policy prohibits the merge", night.report)


if __name__ == "__main__":
    unittest.main()
