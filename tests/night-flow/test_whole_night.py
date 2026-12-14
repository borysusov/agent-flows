"""Whole fake nights on a FakeWorld: three tickets, cap 2, a real git origin, with GitHub
failing the ways real nights met, and the owner's own git config."""

import _thread
import json
import threading
import unittest

import fake_faults as ff
from fake_launch import FakeClock
from fake_night import ThreadClock, patched, statuses, whole_night, world_of
from fake_repo import BINARY, LATIN_1, commit, git, hostile_config, write
from fake_team import DONE, FakeTeam, committed
from fake_world import behind_gh
from fakes import nf
from test_preflight import signed_in

ALL_MERGED = {1: "merged", 2: "merged", 3: "merged"}
# a plain refusal, no outage: the call fails at once
NOT_ACCESSIBLE = "HTTP 403: Resource not accessible by integration (https://api.github.com/graphql)"


def labels_of(world, n):
    """The label names issue `n` has on the FakeWorld now."""
    return [name for name, _ in world.issues[n]["labels"]]


class Night(unittest.TestCase):
    def assert_all_merged(self, night):
        self.assertEqual(statuses(night), ALL_MERGED, "\n".join(night.lines))
        self.assertEqual([i["state"] for i in night.world.issues.values()], ["CLOSED"] * 3)

    def assert_ends_with_report(self, night):
        self.assertIn("## Merged", night.report, "\n".join(night.lines))


class CalmNight(Night):
    def test_every_ticket_merges_the_night_pr_opens_and_the_issues_close(self):
        night = whole_night(self)
        self.assert_all_merged(night)
        self.assertEqual(night.code, 0)
        (draft,) = [p for p in night.world.prs.values() if p["draft"]]
        self.assertEqual(draft["head"], "night/2026-12-06")

    def test_github_s_lag_after_a_push_a_merge_and_a_label_changes_nothing(self):
        night = whole_night(self, setup=lambda w, _: w.lag.update(checks=2, merge=2, label=1))
        self.assert_all_merged(night)


# the build's answer when the test writer's tests already pass: no code, its checks green
PASSED = {**DONE, "checks": [{"command": "npm test", "exit": 0, "tail": "1 passed"}]}


class UncommittedBuild(FakeTeam):
    """A build that edits a tracked file, forgets to commit it, and says done."""

    def build(self, asked):
        write(asked.worktree, {"src/app.js": "export const app = 2\n"})
        return PASSED


class TestOnlyTickets(Night):
    """A ticket that only asks for a test: its test passes on the code as it is (#505)."""

    def stopped(self, night, reason):
        self.assertEqual(statuses(night), {1: "stopped"}, "\n".join(night.lines))
        self.assertIn(reason, night.tickets["1"]["reason"])

    def test_the_test_writer_s_commits_merge_when_the_build_needs_no_code(self):
        night = whole_night(self, tickets=(1,), team=FakeTeam(fails={"build": PASSED}))
        self.assertEqual(statuses(night), {1: "merged"}, "\n".join(night.lines))
        self.assertIsNone(night.tickets["1"].get("reason"))
        (pr,) = [p for p in night.world.prs.values() if not p["draft"]]
        head, _ = pr["merged"]
        self.assertEqual(night.world.origin.git("show", f"{head}:test/t1.test.js").returncode, 0)

    def test_a_build_that_leaves_its_code_uncommitted_stops(self):
        night = whole_night(self, tickets=(1,), team=UncommittedBuild())
        self.stopped(night, "the implementer left changes it didn't commit")

    def test_done_with_no_code_and_no_passing_check_stops(self):
        failed = {**DONE, "checks": [{"command": "npm test", "exit": 1, "tail": "1 failed"}]}
        for answer in (DONE, failed):
            night = whole_night(self, tickets=(1,), team=FakeTeam(fails={"build": answer}))
            self.stopped(night, "the implementer said done with no code and no passing check")

    def test_with_no_test_writer_a_build_that_commits_nothing_still_stops(self):
        def setup(world, _):
            world.issues[1]["labels"].append([nf.TESTS_OFF, 0])

        night = whole_night(self, tickets=(1,), setup=setup, team=FakeTeam(fails={"build": PASSED}))
        self.stopped(night, "the implementer said done but made no commits")

    def test_with_every_criterion_by_hand_a_build_that_commits_nothing_still_stops(self):
        def setup(world, _):
            world.issues[1]["body"] = "Make t1.\n\n## Acceptance criteria\n\n- [ ] By hand\n"

        night = whole_night(self, tickets=(1,), setup=setup, team=FakeTeam(fails={"build": PASSED}))
        self.stopped(night, "the implementer said done but made no commits")


# the ticket review's answer when the change crosses a line prep's notes drew (#515)
CROSSED = (
    "Crosses notes.md: 'the 25 ms threshold is the owner's call; stop and ask'.\n"
    "src/t1.js:1 makes it 25.5 ms.\n"
    "Options: keep 25 ms, or take 25.5 ms and update the ADR."
)


class CrossedNoteTeam(FakeTeam):
    """A ticket review that finds a line of prep's notes crossed; it records each agent run."""

    def __init__(self):
        super().__init__(fails={"ticket-review": {"status": "question", "message": CROSSED}})
        self.kinds = []

    def __call__(self, asked):
        self.kinds.append(asked.kind)
        return super().__call__(asked)


class CrossedNote(Night):
    def test_a_review_question_on_a_crossed_note_stops_the_ticket_with_no_fix_try(self):
        team = CrossedNoteTeam()
        night = whole_night(self, tickets=(1,), team=team)
        self.assertEqual(statuses(night), {1: "stopped"}, "\n".join(night.lines))
        self.assertNotIn("review-fix", team.kinds)
        self.assertEqual(night.tickets["1"]["kind"], "review")
        self.assertIn(
            "the ticket review says question: Crosses notes.md", night.tickets["1"]["reason"]
        )
        self.assertIn("Options: keep 25 ms", night.tickets["1"]["reason"])


class GitHubFails(Night):
    """GitHub errors through the night: every ticket should still merge (#447, #454)."""

    def test_transient_errors_that_come_and_go(self):
        def setup(world, _):
            world.fail("read", ff.SOMETHING_WENT_WRONG, skip=5, times=2)
            world.fail("pr create", ff.SOMETHING_WENT_WRONG, skip=1)
            world.fail("issue close", ff.GRAPHQL_BAD_GATEWAY)

        self.assert_all_merged(whole_night(self, setup=setup))

    def test_a_transient_error_on_a_read_or_a_merge_is_waited_out(self):
        def setup(world, _):
            world.fail("pr view", ff.SOMETHING_WENT_WRONG, skip=2, times=2)
            world.fail("pr merge", ff.BAD_GATEWAY)

        self.assert_all_merged(whole_night(self, setup=setup))

    def test_an_outage_that_fails_only_writes(self):
        def setup(world, _):
            world.fail("write", ff.SOMETHING_WENT_WRONG, skip=3, times=6)

        self.assert_all_merged(whole_night(self, setup=setup))

    def test_a_write_that_lands_on_github_and_still_errors(self):
        def setup(world, _):
            world.fail("pr merge", ff.BAD_GATEWAY, lands=True)
            world.fail("pr create", ff.BAD_GATEWAY, lands=True, skip=1)

        night = whole_night(self, setup=setup)
        self.assert_all_merged(night)
        self.assertEqual(len([p for p in night.world.prs.values() if not p["draft"]]), 3)

    def test_a_merge_that_lands_and_errors_is_seen_merged_on_the_next_look(self):
        night = whole_night(
            self, setup=lambda w, _: w.fail("pr merge", ff.BAD_GATEWAY, lands=True, times=2)
        )
        self.assert_all_merged(night)
        self.assertEqual(len(night.world.sent("pr merge")), 3)  # none merged twice

    def test_a_secondary_rate_limit_is_waited_out(self):
        night = whole_night(
            self, setup=lambda w, _: w.fail("write", ff.SECONDARY_LIMIT, skip=2, seconds=120)
        )
        self.assert_all_merged(night)
        self.assertTrue(any("rate limit" in x for x in night.lines))

    def test_a_label_edit_that_fails_still_ends_the_night_with_its_report(self):
        def setup(world, _):
            world.fail(
                lambda a: "--add-label" in a or "--remove-label" in a, ff.LABEL_FAILED, times=None
            )
            world.fail("pr merge", ff.RULESET, times=1)  # one ticket stops: the stop label

        night = whole_night(self, setup=setup)
        self.assertEqual(sorted(statuses(night).values()), ["merged", "merged", "stopped"])
        self.assert_ends_with_report(night)
        self.assertTrue(any("could not add label" in x for x in night.lines))

    def test_a_hung_merge_gives_up_and_the_next_look_merges(self):
        def setup(world, _):
            world.hang_cap = 0.2
            world.fail("pr merge", ff.HANG)

        self.assert_all_merged(whole_night(self, setup=setup))

    # #470: the deleted ticket is not ready, the others run
    def test_an_issue_deleted_during_the_night(self):
        def setup(world, _):
            world.when("pr create", lambda: world.delete(3))

        night = whole_night(self, setup=setup, cap=1)
        self.assertEqual(statuses(night).get(1), "merged", "\n".join(night.lines))
        self.assertEqual(statuses(night).get(2), "merged", "\n".join(night.lines))
        self.assert_ends_with_report(night)

    def test_a_ticket_that_can_t_be_read_waits_and_the_others_run(self):
        # #470: one queued issue GitHub refuses to show is not ready; the queue goes on
        def setup(world, _):
            world.fail("issue view 3", NOT_ACCESSIBLE, times=None)

        night = whole_night(self, setup=setup, cap=1)
        self.assertEqual(statuses(night), {1: "merged", 2: "merged"}, "\n".join(night.lines))
        self.assertIn("can't be read", night.tickets["_night"]["notReady"]["3"])
        self.assert_ends_with_report(night)
        self.assertEqual(night.parts.stops.reasons, [])

    def test_a_ticket_whose_spec_issue_is_missing_is_not_ready_and_the_others_run(self):
        # #507: its spec line names #9, which this repo doesn't have
        def setup(world, _):
            world.issues[2]["body"] += "\n## Parent #9\n"

        night = whole_night(self, setup=setup, cap=1)
        self.assertEqual(statuses(night), {1: "merged", 3: "merged"}, "\n".join(night.lines))
        why = "spec #9 not found in this repo: fix or remove the ticket's spec line"
        self.assertEqual(night.tickets["_night"]["notReady"]["2"], why)
        self.assertIn(f"#2: {why}", night.report)
        self.assertNotIn("rate limit or errors", night.report)
        self.assertEqual(len(night.world.sent("issue view 9")), 1)  # one look a night
        # the spec line comes from the night's snapshot: no queue read pulls a ticket's body
        reads = [c for c in night.world.sent("issue view") if "blockedBy" in ",".join(c)]
        self.assertTrue(reads)
        self.assertFalse([c for c in reads if "body" in ",".join(c).split(",")])

    def test_a_spec_look_github_refuses_otherwise_leaves_the_ticket_to_its_start(self):
        # #507: a plain refusal is no missing spec; the ticket's start decides, asked once
        def setup(world, _):
            world.issues[2]["body"] += "\n## Parent #9\n"
            world.fail("issue view 9", NOT_ACCESSIBLE, times=None)

        night = whole_night(self, setup=setup, cap=1)
        self.assertNotIn("2", night.tickets["_night"].get("notReady", {}))
        self.assertIn("2", night.tickets, "\n".join(night.lines))  # it started
        self.assertEqual(statuses(night)[1], "merged")
        self.assertEqual(statuses(night)[3], "merged")
        # once by the queue, however often it reads, and once by the ticket's start
        self.assertEqual(len(night.world.sent("issue view 9")), 2)

    def test_github_down_on_a_spec_look_is_waited_out_and_its_ticket_runs(self):
        # #507: an outage is no missing spec
        def setup(world, _):
            world.issue(9, "Spec", "The spec.", labels=["spec"])
            world.issues[2]["body"] += "\n## Parent #9\n"
            world.fail("issue view 9", ff.SOMETHING_WENT_WRONG, times=8)

        night = whole_night(self, setup=setup, cap=1)
        self.assertEqual(statuses(night), ALL_MERGED, "\n".join(night.lines))
        self.assertNotIn("2", night.tickets["_night"].get("notReady", {}))

    def test_an_issue_deleted_at_the_night_s_end_still_ends_it_with_its_report(self):
        # #467: the end's label read fails for #1; the other end chores and the report go on
        def setup(world, _):
            world.when("pr create --draft", lambda: world.delete(1))

        night = whole_night(self, setup=setup)
        self.assertEqual(statuses(night), ALL_MERGED, "\n".join(night.lines))
        self.assert_ends_with_report(night)
        self.assertNotIn(nf.TONIGHT, labels_of(night.world, 2))
        self.assertFalse(list(night.parts.folder.worktrees.glob("*")))


class GraphQLDown(Night):
    """REST answering says nothing of GraphQL: the probe (`gh api rate_limit`) stays up while
    `pr view` and merges fail (#447, #468)."""

    def test_a_quarter_hour_graphql_outage_is_waited_out(self):
        def setup(world, _):
            world.fail(graphql, ff.SOMETHING_WENT_WRONG, skip=25, seconds=900)

        self.assert_all_merged(whole_night(self, setup=setup))

    def test_one_call_that_always_fails_while_its_class_answers_fails_alone(self):
        def setup(world, _):
            world.fail(ci_look_at_pr_100, ff.SOMETHING_WENT_WRONG, times=None)

        # each thread runs on its own clock: the other tickets may end before the failing
        # call's quarter hour is up, so another ticket's GraphQL read goes through during
        # each of its pauses, as it would on a real night's shared clock
        pause = nf.Outage.pause

        queue_waits = []  # after each pause: whether the queue holds new tickets back

        def pause_while_others_read(outage, seconds):
            pause(outage, seconds)
            outage.answered((nf.READ, nf.GRAPHQL))
            queue_waits.append(outage.down())

        patched(self, nf.Outage, "pause", pause_while_others_read)
        night = whole_night(self, setup=setup)
        done = statuses(night)
        self.assertEqual(sorted(done.values()), ["merged", "merged", "stopped"], night.lines)
        stopped = next(k for k, v in done.items() if v == "stopped")
        self.assertEqual(night.tickets[str(stopped)]["kind"], "github")
        # that one call's wait never held new tickets back. (Not the order of night.lines:
        # #3 starts once a ticket ends and frees its slot, whenever its thread gets there.)
        self.assertTrue(queue_waits)
        self.assertNotIn(True, queue_waits)


def ci_look_at_pr_100(args):
    """The CI wait's look at PR 100 (not cleanup's look at its state): a query GitHub can't
    run, whatever else answers."""
    return args[:3] == ("pr", "view", "https://github.com/o/app/pull/100") and "state" not in args


def graphql(args):
    """A gh call GitHub serves by GraphQL: all but `gh api` (REST) calls."""
    return args[0] != "api" or args[1] == "graphql"


class Checks(Night):
    def test_a_required_check_that_never_reports_stops_its_tickets_and_the_night_ends(self):
        patched(self, nf.ci_wait, "CI_TIMEOUT", 600)  # 20 looks, not 120
        night = whole_night(
            self, setup=lambda w, _: w.required.append("deploy"), requiredChecks=["deploy"]
        )
        self.assertEqual(statuses(night), {1: "stopped", 2: "stopped", 3: "stopped"})
        self.assertIn("timed out after 10 min waiting for CI", night.report)
        self.assertEqual(night.world.sent("pr merge"), [])

    def test_a_red_check_is_re_run_once_then_fixed(self):
        night = whole_night(self, setup=lambda w, _: w.red.update(test=3))
        self.assert_all_merged(night)
        self.assertTrue(night.world.sent("run rerun"))


class MergeRefusals(Night):
    def test_strict_up_to_date_rules_make_prs_behind_and_they_rebase(self):
        # gh refuses a behind PR "is not mergeable: the head branch is not up to date": the
        # ticket rebases onto the night branch and merges (#471)
        night = whole_night(self, setup=lambda w, _: setattr(w, "strict", True))
        self.assert_all_merged(night)
        self.assertTrue(any("rebasing" in x for x in night.lines))  # a PR was behind

    def test_five_tickets_at_once_under_strict_rules_all_merge_with_no_rebase_try(self):
        # each merge leaves the others behind: a rebase that applies cleanly is no conflict,
        # so it takes no rebase try and proposes no lanes (#471)
        night = whole_night(
            self, tickets=(1, 2, 3, 4, 5), cap=5, setup=lambda w, _: setattr(w, "strict", True)
        )
        self.assertEqual(set(statuses(night).values()), {"merged"}, "\n".join(night.lines))
        self.assertTrue(any("behind" in x for x in night.lines))
        self.assertNotIn("conflicted", night.report)

    def test_a_conflict_with_the_night_branch_is_rebased_and_merges(self):
        code = {n: {"src/app.js": f"export const app = {n}0\n"} for n in (1, 2, 3)}
        night = whole_night(self, team=FakeTeam(code=code))
        self.assert_all_merged(night)

    def test_github_calling_a_clean_pr_not_mergeable_once_still_merges(self):
        self.assert_all_merged(
            whole_night(self, setup=lambda w, _: w.fail("pr merge", ff.NOT_MERGEABLE))
        )

    def test_a_ruleset_refusal_stops_only_its_ticket_with_github_s_reason(self):
        night = whole_night(self, setup=lambda w, _: setattr(w, "blocked", ("ticket/2-",)))
        self.assertEqual(statuses(night), {1: "merged", 2: "stopped", 3: "merged"})
        self.assertIn("the base branch policy prohibits the merge", night.report)
        self.assertNotIn("--auto", night.report)  # gh's advice for a person, not the reason
        merges = [c for c in night.world.sent("pr merge") if c[2] == night.tickets["2"]["pr"]]
        self.assertEqual(len(merges), 1)  # no rebase try, no second merge
        self.assertNotIn("conflicted", night.report)  # no gap that proposes lanes

    def test_a_merge_refused_in_the_race_after_a_green_look_stops_only_its_ticket(self):
        night = whole_night(self, setup=lambda w, _: w.fail("pr merge", ff.RULESET))
        self.assertEqual(sorted(statuses(night).values()), ["merged", "merged", "stopped"])
        self.assertIn("Repository rule violations found", night.report)
        self.assertEqual(night.code, 1)
        self.assertEqual(night.code, 1)

    def test_a_push_a_ruleset_rejects_stops_only_its_ticket(self):
        night = whole_night(self, setup=reject_pushes_to("ticket/2-"), cap=1)
        self.assertEqual(statuses(night), {1: "merged", 2: "stopped", 3: "merged"})
        self.assertEqual(night.parts.stops.reasons, [])
        self.assertEqual(night.tickets["2"]["kind"], "push-rejected")
        stop = night.tickets["2"]["reason"]
        self.assertIn("Cannot force-push to this branch (non_fast_forward)", stop)  # GitHub's
        self.assertIn("(pre-receive hook declined)", stop)  # and git's, in any order


def reject_pushes_to(prefix):
    """A setup: origin rejects each push to a branch starting with `prefix`, as GitHub does for
    a ruleset that blocks force pushes (non_fast_forward) on those branches."""

    def setup(world, _):
        hook = world.origin.path / "hooks" / "pre-receive"
        hook.write_text(
            "#!/bin/sh\nwhile read old new ref; do\n"
            f'  case "$ref" in refs/heads/{prefix}*)\n'
            '    echo "error: GH013: Repository rule violations found for $ref." >&2\n'
            '    echo "- Cannot force-push to this branch (non_fast_forward)" >&2\n'
            "    exit 1;;\n  esac\ndone\n"
        )
        hook.chmod(0o755)

    return setup


class SecondTries(Night):
    """Tickets GitHub stopped get their second try on the queue, side by side (#463)."""

    def test_tickets_a_merge_outage_stopped_merge_side_by_side_on_their_second_try(self):
        down = [True]  # GitHub's merges are down until the queue ends

        def setup(world, _):
            world.fail(lambda a: a[:2] == ("pr", "merge") and down[0], ff.SOMETHING_WENT_WRONG)
            world.faults[-1].times = None

        second_try, finish, on = nf.SecondTry.run, nf.TicketFlow.finish, []

        def back_as_the_queue_ends(self_):
            down[0] = False
            return second_try(self_)

        def finish_on_its_thread(flow, n, *a):
            on.append((n, threading.current_thread() is threading.main_thread()))
            finish(flow, n, *a)

        # other writes going through never make a waiting merge's trouble its own (#468)
        patched(self, nf.outage, "OUTAGE_OWN", 2 * nf.OUTAGE_LIMIT)
        patched(self, nf.SecondTry, "run", back_as_the_queue_ends)
        patched(self, nf.TicketFlow, "finish", finish_on_its_thread)
        night = whole_night(self, setup=setup)
        self.assert_all_merged(night)
        # each on its own queue thread, none on the main thread one after another
        self.assertEqual(sorted(on), [(1, False), (2, False), (3, False)], night.lines)
        self.assertEqual(night.tickets["_night"]["secondTry"], ["1", "2", "3"])


class Resumed(Night):
    def test_ctrl_c_during_a_second_try_keeps_its_green_pr_for_the_resumed_night(self):
        # a start that Ctrl+C stopped while #3's second try waited on its green PR
        branch = "ticket/3-ticket-3"

        def setup(world, top):
            git("switch", "-qc", branch, cwd=top)
            commit(top, {"src/t3.js": "export const t3 = () => 3\n"}, "t3")
            git("push", "-q", "origin", branch, cwd=top)
            git("switch", "-q", "main", cwd=top)
            url = world.run(("pr", "create", "--base", "main", "--head", branch, "--title", "t3"))
            url = url.stdout.strip()
            state = top.parent / "state" / "2026-12-06"
            state.mkdir(parents=True)
            record = {"status": "running", "title": "Ticket 3", "branch": branch, "pr": url}
            results = {"_night": {"secondTry": ["3"]}, "3": record}
            (state / "results.json").write_text(json.dumps(results))
            issues = {str(n): i for n, i in world.issues.items()}
            nf.NightFolder(state).write_snapshot(
                {
                    "started": "2026-12-06T00:00:00Z",
                    "tickets": [1, 2, 3],
                    "bodies": {k: nf.body_hash(i["body"]) for k, i in issues.items()},
                    "titles": {k: i["title"] for k, i in issues.items()},
                    "lanes": {k: "" for k in issues},
                }
            )

        night = whole_night(self, setup=setup)
        self.assert_all_merged(night)
        prs = [p for p in night.world.prs.values() if p["head"] == branch]
        self.assertEqual([night.world.pr_state(p) for p in prs], ["MERGED"])  # never redone


class StoppedNight(Night):
    """Ctrl+C or a hang-up while a ticket is inside its merge (#504)."""

    def test_a_merge_that_lands_as_the_stop_kills_its_call_is_recorded_merged(self):
        def setup(world, _):
            world.fail("pr merge", ff.STOPPED, lands=True)
            world.when("pr merge", _thread.interrupt_main)  # Ctrl+C as GitHub merges

        night = whole_night(self, tickets=(1,), cap=1, setup=setup)
        self.assertEqual(night.code, 130)
        self.assertEqual(statuses(night), {1: "merged"}, "\n".join(night.lines))
        self.assertEqual(night.world.issues[1]["state"], "CLOSED")
        self.assertNotIn(nf.STOP_LABEL, labels_of(night.world, 1))
        self.assertNotIn("ticket/1-ticket-1", night.world.origin.git("branch").stdout)

    def test_a_merge_the_stop_kills_before_github_makes_it_leaves_the_ticket_to_resume(self):
        def setup(world, _):
            world.fail("pr merge", ff.STOPPED)  # killed before it reached GitHub
            world.when("pr merge", _thread.interrupt_main)

        night = whole_night(self, tickets=(1,), cap=1, setup=setup)
        self.assertEqual(night.code, 130)
        self.assertEqual(night.tickets["1"]["reason"], nf.BY_YOU, "\n".join(night.lines))
        self.assertEqual([night.world.pr_state(p) for p in night.world.prs.values()], ["OPEN"])


class OwnersGitConfig(Night):
    """The owner's own git config and files: the script's git should not care (#464, #474)."""

    def hostile(self, *knobs, **kw):
        return whole_night(self, setup=lambda w, top: hostile_config(top, *knobs), **kw)

    def test_hooks_that_fail(self):
        self.assert_all_merged(self.hostile("hooks"))

    def test_commit_signing_that_fails(self):
        code = {n: {"src/app.js": f"export const app = {n}0\n"} for n in (1, 2, 3)}
        self.assert_all_merged(self.hostile("gpgsign", team=FakeTeam(code=code)))

    def test_diff_no_prefix_color_and_quoted_paths(self):
        code = {1: {"src/café.js": "export const t1 = () => 1\n"}}
        self.assert_all_merged(
            self.hostile("noprefix", "color", "quotepath", team=FakeTeam(code=code))
        )

    def test_a_latin_1_file(self):
        code = {1: {"data/prices.csv": LATIN_1, "src/t1.js": "export const t1 = () => 1\n"}}
        self.assert_all_merged(whole_night(self, team=FakeTeam(code=code)))

    def test_a_binary_file(self):
        code = {1: {"assets/logo.bin": BINARY, "src/t1.js": "export const t1 = () => 1\n"}}
        self.assert_all_merged(whole_night(self, team=FakeTeam(code=code)))


class LoudTeam(FakeTeam):
    """A team whose code agent writes mentions and closing keywords in its answer (#484 L7)."""

    SAID = "Thanks @alice and @acme/web; see `@keep/me`. Fixes #9, closes acme/app#8, mail a@b.io"

    def build(self, asked):
        super().build(asked)
        return {"status": "done", "message": self.SAID, "decisions": [f"Resolves #7: {self.SAID}"]}

    def job(self, asked):
        if asked.kind == "night-review":
            return {"status": "done", "message": "one", "findings": [self.SAID], "covered": []}
        return super().job(asked)


class QuietPrBodies(Night):
    """#484 L7: what agents write goes into PR bodies without notifying anyone or closing an
    issue night-flow didn't name."""

    def test_agents_text_mentions_no_one_and_closes_nothing_in_either_pr(self):
        night = whole_night(self, team=LoudTeam(), cap=1)
        self.assert_all_merged(night)
        bodies = [(p["head"], p["body"]) for p in night.world.prs.values()]
        for head, body in bodies:
            self.assertIn("`@alice` and `@acme/web`; see `@keep/me`", body)
            self.assertIn("mail a@b.io", body)
            self.assertNotRegex(body, r"(?<![`\w])@\w")
            closes = nf.CLOSING.findall(body)
            self.assertEqual(closes, ["Closes "] if head.startswith("ticket/") else [], body)
        heads = sorted(h.split("/")[0] for h, _ in bodies)  # 3 tickets, the fix, the night
        self.assertEqual(heads, ["night", "review-fix", "ticket", "ticket", "ticket"])


# the night review's findings, and a night fix that leaves them to the owner (#512)
FINDING = "config.js:3 the documented limit changed, which the ticket's note says must not"
OTHER = "api.js:9 a typo in an error message"
WHY = "the ticket's note says the limit stays: the owner's call"
DANGER = "merged as it is, the limit changes without the owner's OK"
LEAVES_ONE = {
    **DONE,
    "left": [{"finding": 1, "why": WHY}],
    "fixed": [],
    "checks": [],
    "danger": DANGER,
}


class LeavingTeam(FakeTeam):
    """A night review that finds `findings`, and a night fix that answers `fix` (by default
    it leaves the one finding, with a danger, to the owner); with `commit` it commits a fix
    first."""

    def __init__(self, fix=LEAVES_ONE, findings=(FINDING,), commit=False):
        super().__init__()
        self.fix_answer, self.findings, self.commit = fix, list(findings), commit

    def job(self, asked):
        if asked.kind == "night-review":
            return {**DONE, "findings": self.findings, "covered": []}
        if asked.kind == "night-fix":
            if self.commit:
                committed(asked.worktree, {"api.js": "// typo fixed\n"}, "fix: review")
            return self.fix_answer
        return super().job(asked)


def no_night_pr(world, _):
    """GitHub refuses to open the night PR, every time: the night ends with no night PR URL."""

    def night_pr_create(args):
        args = list(map(str, args))
        return (
            args[:2] == ["pr", "create"]
            and "--head" in args
            and (args[args.index("--head") + 1].startswith("night/"))
        )

    world.fail(night_pr_create, "HTTP 422: Validation Failed (refused)", times=None)


class ReviewLeavesADecision(Night):
    """#512: a night fix that commits nothing and leaves every finding to the owner is no
    stop; whenever the review's fix leaves findings, the report and the end box say not to
    merge yet, before any merge line."""

    def night(self, team, setup=None):
        view = nf.View(live=False, style=nf.Style())
        view.fancy = True  # on a terminal: the end box, its lines cut to the terminal's width
        return whole_night(self, tickets=(1,), team=team, view=view, setup=setup)

    def fix_of(self, night):
        return json.loads(night.parts.folder.fix.read_text())

    def assert_held_first(self, night, held):
        """The report's first line after its title is `held`, before any merge line; the page
        says it too, and the end box shows its start above the merge line."""
        lines = night.report.splitlines()
        self.assertEqual(lines[2], held, night.report)
        merge = [i for i, x in enumerate(lines) if "merge its PR" in x]
        self.assertTrue(all(i > 2 for i in merge), night.report)
        page = night.parts.folder.path / "report.html"
        self.assertIn("don&#x27;t merge yet", page.read_text())
        box = night.out.splitlines()
        at = next(i for i, x in enumerate(box) if "don't merge yet" in x)
        self.assertIn(f"│ {held[:40]}", box[at])
        self.assertTrue(all(i > at for i, x in enumerate(box) if "merge its PR" in x), box)

    def test_the_fix_is_left_to_the_owner_with_its_why_and_danger(self):
        night = self.night(LeavingTeam())
        fix = self.fix_of(night)
        self.assertEqual(fix["status"], "left", "\n".join(night.lines))
        self.assertNotIn("made no commits", fix["reason"])
        self.assertIn(WHY, fix["reason"])
        self.assertIn(DANGER, fix["reason"])
        self.assertNotIn("kind", fix)  # no gap: night-flow did its job

    def test_the_report_and_the_end_box_say_don_t_merge_before_the_merge_line(self):
        night = self.night(LeavingTeam())
        pr = night.tickets["_night"]["nightPr"]["url"]
        held = f"Night PR {pr}: don't merge yet, the review left 1 finding for you to decide: {WHY}"
        self.assert_held_first(night, held)
        self.assertTrue(any("merge its PR" in x for x in night.report.splitlines()))

    def test_a_fix_that_merges_one_finding_and_leaves_one_still_says_don_t_merge(self):
        fix = {**LEAVES_ONE, "left": [{"finding": 2, "why": WHY}], "fixed": [{"finding": 1}]}
        night = self.night(LeavingTeam(fix, findings=(OTHER, FINDING), commit=True))
        self.assertEqual(self.fix_of(night)["status"], "merged", "\n".join(night.lines))
        pr = night.tickets["_night"]["nightPr"]["url"]
        held = f"Night PR {pr}: don't merge yet, the review left 1 finding for you to decide: {WHY}"
        self.assert_held_first(night, held)

    def test_two_left_findings_are_counted_in_the_plural(self):
        left = [{"finding": 1, "why": WHY}, {"finding": 2, "why": "a second call"}]
        night = self.night(LeavingTeam({**LEAVES_ONE, "left": left}, findings=(FINDING, OTHER)))
        pr = night.tickets["_night"]["nightPr"]["url"]
        held = (
            f"Night PR {pr}: don't merge yet, the review left 2 findings for you to decide: {WHY}"
        )
        self.assert_held_first(night, held)

    def test_with_no_night_pr_the_night_branch_is_not_to_merge_yet(self):
        night = self.night(LeavingTeam(), setup=no_night_pr)
        self.assertIsNone(night.tickets["_night"]["nightPr"]["url"], "\n".join(night.lines))
        held = f"Night branch: don't merge yet, the review left 1 finding for you to decide: {WHY}"
        self.assert_held_first(night, held)

    def test_the_night_pr_says_don_t_merge_first_in_its_summary(self):
        night = self.night(LeavingTeam())
        (body,) = [p["body"] for p in night.world.prs.values() if p["draft"]]
        summary = body.split("## Summary\n\n", 1)[1].splitlines()
        self.assertEqual(
            summary[0], f"- Don't merge yet: the review left 1 finding for you to decide: {WHY}"
        )

    def test_a_done_with_no_commits_that_leaves_nothing_still_stops(self):
        fix = {**DONE, "left": [], "fixed": [], "checks": []}
        fix = self.fix_of(self.night(LeavingTeam(fix)))
        self.assertEqual(fix["status"], "stopped")
        self.assertEqual(fix["reason"], "the night fix agent said done but made no commits")


class Clocks(unittest.TestCase):
    def test_each_thread_waits_on_its_own_time_and_retry_after_on_the_shared_one(self):
        clock = ThreadClock()
        clock.sleep(30)
        other = threading.Thread(target=clock.sleep, args=(60,))
        other.start()
        other.join()
        self.assertEqual((clock.now(), clock.shared()), (30, 90))


class OneCall(unittest.TestCase):
    """One gh call through the real nf.GitHub, on the FakeWorld."""

    def setUp(self):
        _, self.top, self.world = world_of(self, [1, 3])
        behind_gh(self, self.world)
        clock = FakeClock()
        patched(self, nf.process, "clock", clock.now)
        patched(self, nf.process, "pause", clock.sleep)
        self.github = nf.GitHub(log=lambda msg: None)

    def test_a_deleted_issue_is_no_network_error_and_is_asked_once(self):
        self.world.delete(3)
        with self.assertRaises(RuntimeError) as e:
            self.github.json("issue", "view", "3", "--json", "number")
        self.assertNotIsInstance(e.exception, nf.NetworkError)
        self.assertEqual(len(self.world.sent("issue view")), 1)

    def test_within_a_budget_github_down_is_waited_out_only_until_it_ends(self):
        # #463: the second tries share one budget, so it can't add an hour per ticket
        self.world.fail("issue view", ff.SOMETHING_WENT_WRONG, times=None)
        with self.github.waits_at_most(600):
            with self.assertRaises(nf.GitHubDown) as e:
                self.github.json("issue", "view", "1", "--json", "number")
            self.assertLess(nf.process.clock(), 700)  # the budget, and gh's own quick retries
            self.assertIn("10 min", str(e.exception))
            spent = nf.process.clock()
            with self.assertRaises(nf.GitHubDown):  # the budget is spent: no more waits
                self.github.json("issue", "view", "3", "--json", "number")
            self.assertLess(nf.process.clock() - spent, 60)  # gh's own quick retries only
        self.world.faults.clear()
        self.world.fail("issue view", ff.SOMETHING_WENT_WRONG, times=8)  # a blip after it
        # waited out as before: the spent budget left no class failing at once
        self.assertEqual(self.github.json("issue", "view", "3", "--json", "number"), {"number": 3})

    def test_a_budget_counts_time_waited_not_time_passed(self):
        # #463 review: a ticket redone in the second tries runs 40 min with GitHub answering,
        # then GitHub drops a call for a minute: nothing was waited yet, so it waits it out
        with self.github.waits_at_most(1800):
            nf.process.pause(2400)
            self.world.fail("issue view", ff.SOMETHING_WENT_WRONG, times=8)
            got = self.github.json("issue", "view", "1", "--json", "number")
        self.assertEqual(got, {"number": 1})

    def test_reads_answering_never_end_an_outage_of_writes(self):
        # #454: the label is read between tries, and only the write itself can end it
        self.world.labels["x"] = ""
        self.world.fail("write", ff.SOMETHING_WENT_WRONG, times=None)
        with self.assertRaises(nf.GitHubDown):
            self.github.gh("issue", "edit", "1", "--add-label", "x")
        self.assertGreaterEqual(nf.process.clock(), nf.OUTAGE_LIMIT)
        self.assertTrue(self.world.sent("issue view 1"))  # its looks, between the tries
        with self.assertRaises(nf.GitHubDown):  # writes still down: no second hour
            self.github.gh("issue", "edit", "3", "--add-label", "x")
        self.world.faults.clear()
        self.github.gh("issue", "edit", "3", "--add-label", "x")  # a write goes through
        self.assertFalse(self.github.down())

    def test_a_pr_opened_although_gh_failed_is_found_not_opened_again(self):
        self.world.fail("pr create", ff.BAD_GATEWAY, lands=True)
        url = self.github.gh(
            "pr", "create", "--base", "main", "--head", "main", "--title", "t", "--body", "b",
            safe_to_repeat=False,
        )  # fmt: skip
        self.assertEqual(len(self.world.sent("pr create")), 1)
        self.assertEqual([self.world.url(n) for n in self.world.prs], [url])

    def test_a_comment_posted_although_gh_failed_is_not_posted_again(self):
        self.world.fail("issue comment", ff.BAD_GATEWAY, lands=True)
        self.github.gh("issue", "comment", "1", "--body", "hi", safe_to_repeat=False)
        self.assertEqual(len(self.world.sent("issue comment")), 1)

    def preflight_stops(self):
        home = self.top.parent / "home"
        home.mkdir(exist_ok=True)
        cfg = dict(nf.DEFAULTS)
        of = nf.PreflightOf(self.world.repo, "2026-12-06", "main", cfg, ["rebase"], self.top, home)
        return nf.run_preflight(of, self.github, signed_in).stops

    def test_the_preflight_of_a_clone_whose_gh_repo_is_origin_s_has_no_stop(self):
        self.assertEqual(self.preflight_stops(), [])

    def test_a_fork_whose_gh_repo_differs_from_origin_stops_the_preflight(self):
        self.world.fork, self.world.repo = True, "upstream/app"
        (stop,) = self.preflight_stops()
        self.assertIn("origin", stop)


if __name__ == "__main__":
    unittest.main()
