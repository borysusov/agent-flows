"""The CI wait: a ticket's PR from open to merged, or to the reason it can't be, on a fake
GitHub and a fake clock."""

import threading
import unittest
from unittest import mock

from fake_github import FakeGitHub, in_turn
from fake_launch import FakeClock
from fakes import gaps_of, nf, night_state, stopped_on

ci_wait = nf.ci_wait
PR = "https://github.com/o/r/pull/7"
RUN = "https://github.com/o/r/actions/runs/5/job/1"  # an Actions run's link
CODECOV = "https://app.codecov.io/gh/o/r/pull/7"  # an outside app's check links to its own site
MOVED = "Base branch was modified. Review and try the merge again."
HEAD_MOVED = "Head branch was modified. Review and try the merge again."
NOT_MERGEABLE = (
    "Pull request https://github.com/o/r/pull/7 is not mergeable: "
    "the merge commit cannot be cleanly created."
)
BEHIND = "the head branch is not up to date with the base branch"  # gh's reasons, by merge state
POLICY = "the base branch policy prohibits the merge"
DOWN = nf.NetworkError("gh pr view failed: dial tcp: lookup api.github.com: no such host")


def check(name, state="pass", link=""):
    """A statusCheckRollup entry: a check run passed, failed or still running; an Actions
    one (no link, or a link to its run) names its workflow, as GitHub's rollup does."""
    status, conclusion = {
        "pass": ("COMPLETED", "SUCCESS"),
        "fail": ("COMPLETED", "FAILURE"),
        "pending": ("IN_PROGRESS", ""),
    }[state]
    return {
        "__typename": "CheckRun",
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "detailsUrl": link,
        "workflowName": "ci" if not link or "/actions/runs/" in link else "",
    }


def view(sha="aaa", *checks, state="OPEN", merge_state="BLOCKED"):
    """One `gh pr view` answer."""
    return {
        "state": state,
        "mergeStateStatus": merge_state,
        "headRefOid": sha,
        "statusCheckRollup": list(checks),
    }


MERGED = view("x", state="MERGED", merge_state="UNKNOWN")
GREEN = view("aaa", check("test"))


def refused(text):
    """A `gh pr merge` GitHub refused with `text`."""
    return RuntimeError(f"gh pr merge failed: {text}")


class Told:
    """What the CI wait told: its notes (text, warn, kind), log lines, board lines and the
    outside checks it recorded, each in order."""

    def __init__(self):
        self.notes, self.logs, self.board, self.outside = [], [], [], []
        self.merging = []  # each merging(inside) it told
        self.tell = ci_wait.Tell(
            note=lambda text, warn=False, kind=None: self.notes.append((text, warn, kind)),
            log=self.logs.append,
            doing=self.board.append,
            outside=self.outside.append,
            merging=self.merging.append,
        )


class Wait(unittest.TestCase):
    """A CI wait on PR 7 of ticket #1 against a fake GitHub (its `pr view` and `pr merge`
    answers) and a fake clock."""

    def setUp(self):
        # the latest wait()'s GitHub, clock, Told and merge methods, for its test to check
        self.github, self.clock, self.told, self.methods = None, None, None, None

    def wait(self, views, merges=None, required=(), own=None, **kw):
        """Run one CI wait: `views` answers each `pr view` in turn, `merges` each `pr merge`
        (None: it went through). Return its result; the GitHub, clock and Told are kept."""
        answers = {"pr view": in_turn(*views), "pr merge": in_turn(*(merges or [None]))}
        answers.update(kw.pop("answers", {}))
        self.github = FakeGitHub(answers)
        self.clock = kw.pop("clock", FakeClock())
        self.told = Told()
        self.methods = kw.pop("methods", nf.MergeMethods(nf.MERGE_METHODS))
        gates = ci_wait.Gates(list(required), kw.pop("no_ci_wait", nf.NO_CI_WAIT), self.methods)
        waiter = ci_wait.CiWait(
            self.github, self.clock, self.told.tell, kw.pop("stopping", lambda: False)
        )
        pr = ci_wait.WaitPr(PR, kw.pop("issue", 1), kw.pop("snapshot", None))
        return waiter.run(pr, gates, own, **kw)

    def merges(self):
        return [" ".join(c) for c in self.github.sent("pr merge")]


class InsideMerge(Wait):
    """#504: the wait says when its merge call starts and ends; only a call the night's stop
    cut short stays inside, for the stop to read the PR."""

    GREEN = (view("aaa", check("test")), view("aaa", check("test")))

    def test_a_merge_that_errors_on_the_network_ends_its_inside(self):
        result = self.wait([*self.GREEN, MERGED], merges=[DOWN])
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.told.merging, [True, False])

    def test_a_merge_the_stop_cut_short_stays_inside(self):
        with self.assertRaises(nf.Stopped):
            self.wait([*self.GREEN], merges=[nf.Stopped()])
        self.assertEqual(self.told.merging, [True])


class MergeAfterGreen(Wait):
    """#93: the script merges a night PR itself, only once every check on its head commit has
    passed, by that commit's SHA."""

    def test_merges_after_two_green_polls_on_the_head_sha(self):
        result = self.wait(
            [
                view("aaa", check("test", "pending"), check("lint")),
                view("aaa", check("test"), check("lint")),
                view("aaa", check("test"), check("lint")),
                MERGED,
            ]
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.merges(), [f"pr merge {PR} --rebase --match-head-commit aaa"])
        self.assertEqual(self.github.once, self.github.sent("pr merge"))  # never sent twice
        self.assertEqual(self.github.calls[0][:2], ("pr", "view"))

    def test_red_never_merges(self):
        result = self.wait(
            [
                view("aaa", check("test", "fail", RUN), check("lint")),
                view("aaa", check("test", "fail", RUN), check("lint")),  # not re-run yet
                view("aaa", check("test", "fail", RUN + "0"), check("lint")),
            ]
        )
        self.assertIsInstance(result, ci_wait.Red)
        self.assertEqual(nf.names(result.failed), "test")
        self.assertEqual(self.github.sent("run rerun"), [("run", "rerun", "5", "--failed")])
        self.assertEqual(self.merges(), [])
        self.assertEqual(self.told.notes, [(f"{PR} CI red (test), re-running once", False, None)])

    def test_a_check_being_re_run_is_not_green_while_it_hasnt_shown_again(self):
        result = self.wait(
            [
                view("aaa", check("test", "fail", RUN), check("lint")),
                view("aaa", check("test", "fail", RUN), check("lint")),
                view("aaa", check("test", "fail", RUN), check("lint")),
                view("aaa", check("lint")),  # the re-run check, not shown again: not green
                view("aaa", check("test", "pass", RUN + "0"), check("lint")),
                view("aaa", check("test", "pass", RUN + "0"), check("lint")),
                MERGED,
            ]
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.github.sent("pr view")), 7)
        self.assertEqual(self.merges(), [f"pr merge {PR} --rebase --match-head-commit aaa"])

    def test_pending_never_merges(self):
        result = self.wait([view("aaa", check("test", "pending"))])
        self.assertIsInstance(result, ci_wait.Stop)
        self.assertEqual(result.reason.kind, "slow-ci")
        self.assertIn(f"timed out after 60 min waiting for CI on {PR}", result.reason)
        self.assertEqual(self.merges(), [])
        self.assertEqual(self.clock.now(), nf.CI_TIMEOUT)

    def test_one_green_poll_is_not_enough(self):
        result = self.wait(
            [
                view("aaa", check("test")),
                view("aaa", check("test", "pending"), check("e2e", "pending")),  # a late check
                view("aaa", check("test"), check("e2e", "fail")),  # no run to re-run
                view("aaa", check("test"), check("e2e", "fail", RUN)),
            ]
        )
        self.assertIsInstance(result, ci_wait.Red)
        self.assertEqual(self.merges(), [])

    def test_a_new_push_changes_the_sha_and_the_wait_starts_again(self):
        result = self.wait(
            [
                view("aaa", check("test")),
                view("bbb"),  # someone pushed: no checks on the new head yet
                view("bbb", check("test")),
                view("bbb", check("test")),
                MERGED,
            ]
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.merges(), [f"pr merge {PR} --rebase --match-head-commit bbb"])

    def test_green_on_the_old_sha_does_not_count_for_the_new_one(self):
        heads = ["aaa", "bbb", "ccc", "ccc"]
        result = self.wait([*(view(h, check("test")) for h in heads), MERGED])
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.merges(), [f"pr merge {PR} --rebase --match-head-commit ccc"])

    def test_github_refuses_a_merge_after_a_push_and_the_new_head_waits_again(self):
        # the SHA moved between the view and the merge: --match-head-commit refuses
        result = self.wait(
            [
                GREEN,
                GREEN,
                view("bbb", check("test", "pending")),
                view("bbb", check("test")),
                view("bbb", check("test")),
                MERGED,
            ],
            merges=[refused(HEAD_MOVED), None],
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(
            self.merges(),
            [
                f"pr merge {PR} --rebase --match-head-commit aaa",
                f"pr merge {PR} --rebase --match-head-commit bbb",
            ],
        )
        self.assertEqual(self.told.notes, [(f"{PR} merge refused: {HEAD_MOVED}", True, "unmerged")])

    def test_no_checks_at_all_never_merges(self):
        result = self.wait([view("aaa")])
        self.assertEqual(result.reason.kind, "no-ci")
        self.assertIn(f"no CI checks ran on {PR} within 5 minutes", result.reason)
        self.assertEqual(self.merges(), [])
        self.assertGreaterEqual(self.clock.now(), nf.NO_CI_WAIT)
        self.assertEqual(self.told.notes, [(f"#1 no CI checks ran on {PR}", True, "no-ci")])

    def test_a_required_check_that_never_shows_is_never_green(self):
        result = self.wait([view("aaa", check("test"))], required=["e2e"])
        self.assertIn("timed out", result.reason)
        self.assertEqual(self.merges(), [])

    def test_rebase_not_allowed_merges_with_the_next_method(self):
        methods = nf.MergeMethods(
            nf.merge_methods(
                {
                    "rebaseMergeAllowed": False,
                    "squashMergeAllowed": True,
                    "mergeCommitAllowed": True,
                }
            )
        )
        result = self.wait([GREEN, GREEN, MERGED], methods=methods)
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.merges(), [f"pr merge {PR} --squash --match-head-commit aaa"])

    def test_a_merge_method_github_refuses_falls_back_and_says_so(self):
        not_allowed = "Merge method {} merging is not allowed on this repository"
        result = self.wait(
            [GREEN, GREEN, MERGED],
            merges=[
                refused(not_allowed.format("rebase")),
                refused(not_allowed.format("squash")),
                None,
            ],
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual([m.split()[3] for m in self.merges()], ["--rebase", "--squash", "--merge"])
        self.assertEqual(self.methods, ["merge"])
        self.assertEqual(
            self.told.logs,
            [
                "GitHub refused rebase merging here: night PRs merge with squash",
                "GitHub refused squash merging here: night PRs merge with merge",
            ],
        )

    def test_two_tickets_refused_at_once_drop_a_method_once(self):
        methods = nf.MergeMethods(["rebase", "squash", "merge"])
        both = threading.Barrier(2)
        got = []

        def refused_now():
            both.wait()
            got.append(methods.refused("rebase"))

        threads = [threading.Thread(target=refused_now) for _ in range(2)]
        for x in threads:
            x.start()
        for x in threads:
            x.join()
        self.assertEqual(got, ["squash", "squash"])
        self.assertEqual(methods, ["squash", "merge"])
        self.assertEqual(len(methods), 2)
        self.assertIsNone(nf.MergeMethods(["merge"]).refused("merge"))


class WaitTable(Wait):
    """#145: each CI wait rule, one look at a time."""

    def test_merge_tries_per_head_commit(self):
        # a branch that keeps moving under the merge: MERGE_TRIES merges on one head commit
        self.wait([GREEN] * 6 + [MERGED], merges=[refused(HEAD_MOVED)] * 5 + [None])
        self.assertEqual(len(self.merges()), nf.MERGE_TRIES)

    def test_a_new_head_resets_the_rerun_and_the_refusal(self):
        result = self.wait(
            [
                view("aaa", check("test", "fail", RUN)),
                view("bbb", check("test", "fail", RUN + "x")),
                view("bbb", check("test", "fail", RUN + "y")),
            ]
        )
        self.assertEqual(len(self.github.sent("run rerun")), 2)  # its own re-run, not red at once
        self.assertIsInstance(result, ci_wait.Red)

    def test_no_check_at_all_is_no_ci_after_the_wait(self):
        self.wait([view("aaa")], no_ci_wait=60)
        self.assertEqual(self.clock.now(), 60)
        # a required check that never showed is not "no CI"
        result = self.wait([view("aaa")], no_ci_wait=60, required=["test"])
        self.assertEqual(result.reason.kind, "slow-ci")

    def test_a_green_pr_that_never_merges_stalls_out(self):
        result = self.wait([GREEN], merges=[refused(MOVED)])
        self.assertEqual(result.reason.kind, "unmerged")
        self.assertIn(
            "nothing changed for 12 min; GitHub said: Base branch was modified", result.reason
        )
        self.assertEqual(len(self.merges()), nf.MERGE_TRIES)
        self.assertEqual(self.clock.now(), nf.STALL_LIMIT)  # it hasn't changed since the first look
        self.assertEqual(self.told.notes[0], (f"{PR} merge refused: {MOVED}", True, "unmerged"))

    def test_a_slow_call_restarts_the_stall_window(self):
        clock = FakeClock()

        def slow_once(args):  # one look waits out a rate limit: the PR wasn't watched
            if clock.now() == 300:
                clock.at += nf.SLOW_CALL + 1
            return GREEN

        result = self.wait(
            [None], merges=[refused(MOVED)], answers={"pr view": slow_once}, clock=clock
        )
        self.assertEqual(result.reason.kind, "unmerged")
        self.assertEqual(clock.now(), 300 + nf.SLOW_CALL + 1 + nf.STALL_LIMIT)

    def test_the_timeout_is_per_wait(self):
        pending = view("aaa", check("test", "pending"))
        self.wait([pending], clock=FakeClock(5000))
        self.assertEqual(self.clock.now(), 5000 + nf.CI_TIMEOUT)

    def test_a_look_that_ends_past_the_timeout_stops_as_slow_ci(self):
        clock = FakeClock()

        def rate_limited(args):  # the look waits out a rate limit past the CI timeout
            clock.at += nf.CI_TIMEOUT
            return GREEN

        result = self.wait([None], answers={"pr view": rate_limited}, clock=clock)
        self.assertEqual(result.reason.kind, "slow-ci")
        self.assertEqual(self.merges(), [])

    def test_time_spent_waiting_for_github_does_not_count_against_the_timeout(self):
        # #447: a look that waited out GitHub down for over an hour still merges a green PR
        clock = FakeClock()
        looks = iter([GREEN, GREEN, MERGED])

        def after_an_outage(args):
            if not self.github.outage_waits:
                clock.at += nf.CI_TIMEOUT + 60
                self.github.outage_waits = nf.CI_TIMEOUT + 60
            return next(looks)

        result = self.wait([None], answers={"pr view": after_an_outage}, clock=clock)
        self.assertEqual(result, ci_wait.Merged())

    def test_a_look_that_fails_after_waiting_for_github_does_not_use_up_the_timeout(self):
        clock = FakeClock()
        looks = iter([DOWN, GREEN, GREEN, MERGED])

        def down_for_an_hour(args):
            answer = next(looks)
            if answer is DOWN:
                clock.at += nf.CI_TIMEOUT + 60
                self.github.outage_waits = nf.CI_TIMEOUT + 60
            return answer

        result = self.wait([None], answers={"pr view": down_for_an_hour}, clock=clock)
        self.assertEqual(result, ci_wait.Merged())

    def test_a_settled_wait_polls_first(self):
        self.wait([MERGED], settle=True)
        self.assertEqual(self.clock.slept, [nf.POLL])

    def test_merged_closed_and_conflict_end_the_wait(self):
        self.assertEqual(self.wait([view(state="MERGED")]), ci_wait.Merged())
        self.assertEqual(self.wait([view(state="CLOSED")]).reason.kind, "closed")
        self.assertEqual(self.wait([view(merge_state="DIRTY")]), ci_wait.Conflict())
        self.assertNotEqual(ci_wait.Merged(), ci_wait.Conflict())

    def test_a_pr_closed_without_merging_is_closed_by_a_person(self):
        result = self.wait([view(state="CLOSED")])
        gaps = gaps_of(stopped_on(result.reason))
        self.assertEqual(list(gaps), ["PR closed by a person"])
        self.assertIn("pull/7 was closed without merging", gaps["PR closed by a person"])

    def test_outside_checks_never_hold_or_fail_a_pr(self):
        # #117: a pending Vercel status and a red Codecov check don't hold a green PR
        vercel = {"__typename": "StatusContext", "context": "vercel", "state": "PENDING"}
        green = view(
            "aaa", check("test", link=RUN), check("codecov/patch", "fail", CODECOV), vercel
        )
        self.assertEqual(self.wait([green, green, MERGED]), ci_wait.Merged())
        self.assertEqual(self.github.sent("run rerun"), [])  # no re-run, no fix
        self.assertEqual(self.told.outside, [["codecov/patch (fail)", "vercel (pending)"]])
        not_gating = "(not gating: codecov/patch fail, vercel pending)"
        self.assertEqual(self.told.board[0], f"merging PR 7 {not_gating}")

    def test_an_outside_check_named_in_required_checks_still_gates(self):
        red = view("aaa", check("test"), check("codecov/patch", "fail", CODECOV))
        result = self.wait([red, MERGED], required=["codecov/patch"])
        self.assertIsInstance(result, ci_wait.Red)  # no run to re-run: red at once (#383)
        self.assertEqual(nf.names(result.failed), "codecov/patch")

    def test_the_board_says_ci_running_then_green(self):
        pending = view("aaa", check("test", "pending"))
        self.wait([pending, pending, GREEN, GREEN, MERGED])
        self.assertEqual(
            self.told.board,
            ["waiting for CI on PR 7"] * 2 + ["merging PR 7"] * 2,
        )
        self.assertEqual(self.clock.slept, [nf.POLL] * 4)

    def test_one_view_per_look_and_the_run_list_only_on_a_green_one(self):
        self.wait([view("aaa"), GREEN, MERGED])
        calls = [" ".join(c[:2]) for c in self.github.calls]
        self.assertEqual(
            calls, ["pr view", "pr view", f"{RUNS}?head_sha=aaa&per_page=100&page=1", "pr view"]
        )

    def test_ctrl_c_ends_the_wait(self):
        with self.assertRaises(nf.Stopped):
            self.wait([GREEN], stopping=lambda: True)
        self.assertEqual(self.github.calls, [])


def runs(*statuses):
    """One answer to the run list for the head commit: a workflow run per status, named
    after it ("ci queued")."""
    return {"workflow_runs": [{"name": f"ci {s}", "status": s} for s in statuses]}


RUNS = "api repos/o/r/actions/runs"  # the run list for a commit, as the fake GitHub is asked


class RunsStillGoing(Wait):
    """#362: a look is not green while a workflow run for the head commit hasn't finished (a
    job with `needs:` shows its check only once the job it waits on is done)."""

    def test_green_checks_with_a_run_in_progress_do_not_merge(self):
        result = self.wait(
            [GREEN, GREEN, GREEN, MERGED],
            answers={RUNS: in_turn(runs("completed", "in_progress"), runs("completed"))},
        )
        self.assertEqual(result, ci_wait.Merged())
        # the first look saw a run going: two green looks after it, so the merge is on look 3
        self.assertEqual(len(self.github.sent("pr view")), 4)
        self.assertEqual(len(self.merges()), 1)
        self.assertEqual(
            self.github.sent(RUNS)[0],
            ("api", "repos/o/r/actions/runs?head_sha=aaa&per_page=100&page=1"),
        )

    def test_a_run_list_that_cant_be_read_is_not_green(self):
        unreadable = RuntimeError("gh api failed: HTTP 403: Resource not accessible")
        result = self.wait(
            [GREEN, GREEN, GREEN, MERGED],
            answers={RUNS: in_turn(unreadable, runs("completed"))},
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)  # not on look 2: look 1 didn't count
        self.assertIn("can't read the workflow runs", self.told.logs[0])

    def test_a_run_list_that_isnt_json_is_not_green(self):
        result = self.wait(
            [GREEN, GREEN, GREEN, MERGED],
            answers={RUNS: in_turn("<html>", runs("completed"))},
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)
        self.assertIn("can't read the workflow runs", self.told.logs[0])

    def test_a_bug_reading_the_run_list_raises(self):
        with self.assertRaises(TypeError):
            self.wait([GREEN, MERGED], answers={RUNS: TypeError("a bug")})

    def test_a_run_waiting_for_approval_does_not_hold_the_merge(self):
        # a deploy held for an environment's approval may wait for days: not CI
        result = self.wait([GREEN, GREEN, MERGED], answers={RUNS: runs("completed", "waiting")})
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)

    def test_a_timeout_while_runs_still_go_names_them(self):
        result = self.wait([GREEN], answers={RUNS: runs("in_progress", "queued")})
        self.assertEqual(result.reason.kind, "slow-ci")
        self.assertIn(
            f"timed out after 60 min waiting for CI on {PR} (still running: ci in_progress, "
            "ci queued)",
            result.reason,
        )
        self.assertEqual(self.merges(), [])

    def test_a_network_drop_on_the_run_list_is_a_look_that_didnt_happen(self):
        result = self.wait(
            [GREEN, GREEN, GREEN, MERGED],
            answers={RUNS: in_turn(DOWN, runs("completed"))},
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertIn("waiting for GitHub", self.told.logs[0])

    def test_the_board_names_the_runs_still_going(self):
        self.wait(
            [GREEN, GREEN, GREEN, MERGED],
            answers={RUNS: in_turn(runs("completed", "queued", "pending"), runs("completed"))},
        )
        self.assertEqual(
            self.told.board[0], "waiting for CI on PR 7 (still running: ci queued, ci pending)"
        )
        self.assertEqual(self.told.board[1], "merging PR 7")

    def test_no_check_and_no_runs_is_still_no_ci(self):
        result = self.wait([view("aaa")], no_ci_wait=60, answers={RUNS: runs()})
        self.assertEqual(result.reason.kind, "no-ci")
        self.assertEqual(self.github.sent(RUNS), [])  # never green: never asked

    def test_green_with_no_runs_merges_as_before(self):
        result = self.wait([GREEN, GREEN, MERGED], answers={RUNS: runs()})
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)


def status(name, state="FAILURE", link=""):
    """A statusCheckRollup entry for a commit status (not an Actions check run)."""
    return {"__typename": "StatusContext", "context": name, "state": state, "targetUrl": link}


class RedWithoutRun(Wait):
    """#383: a red check with no Actions run to re-run (a commit status, another app's check)
    is red at once, so the CI fix runs, and never waits out the CI timeout."""

    def test_a_red_commit_status_is_red_at_once(self):
        result = self.wait(
            [view("aaa", status("deploy/preview", link="https://ci.example/7"), check("test"))],
            required=["deploy/preview"],
        )
        self.assertIsInstance(result, ci_wait.Red)
        self.assertEqual(nf.names(result.failed), "deploy/preview")
        self.assertEqual(self.github.sent("run rerun"), [])
        self.assertEqual(self.told.notes, [])  # no "re-running once"

    def test_a_red_check_with_no_link_is_red_at_once_and_hides_no_other(self):
        # a status with no link once hid every other link-less status as re-run
        result = self.wait(
            [view("aaa", status("lint"), status("deploy", "PENDING"), check("test"))],
            required=["lint", "deploy"],
        )
        self.assertIsInstance(result, ci_wait.Red)
        self.assertEqual(nf.names(result.failed), "lint")

    def test_a_red_actions_check_beside_a_red_status_is_not_re_run(self):
        # the status stays red whatever a re-run does: the CI fix sees both at once
        result = self.wait(
            [view("aaa", check("test", "fail", RUN), status("deploy"))], required=["deploy"]
        )
        self.assertEqual(nf.names(result.failed), "test, deploy")
        self.assertEqual(self.github.sent("run rerun"), [])

    def test_a_red_status_waits_for_the_actions_run_still_going(self):
        # red at once would start the CI fix with no Actions log: the run gives it one
        red = status("deploy")
        going = {"workflow_runs": [run(5, "in_progress")]}
        done = {"workflow_runs": [run(5, "completed")]}
        result = self.wait(
            [
                view("aaa", red, check("test", "pending", RUN)),
                view("aaa", red, check("test", "fail", RUN)),
            ],
            required=["deploy"],
            answers={RUNS: in_turn(going, done)},
        )
        self.assertEqual(nf.names(result.failed), "deploy, test")
        self.assertEqual(len(self.github.sent("pr view")), 2)  # not red on the first look
        self.assertEqual(
            self.told.board[0], "waiting for CI on PR 7 (deploy red, a workflow run still going)"
        )


def run(run_id, status):
    """One workflow run in the run list for the head commit."""
    return {"id": run_id, "name": f"ci {run_id}", "status": status}


class RedWhileRunGoes(Wait):
    """#380: a red check is re-run only once its workflow run has finished, and a re-run
    GitHub refuses is red, so at worst that ticket stops, never the night."""

    def test_a_refused_re_run_is_red(self):
        refusal = RuntimeError("gh run rerun 5 --failed failed: run 5 cannot be rerun")
        red = view("aaa", check("test", "fail", RUN))
        result = self.wait([red, MERGED], answers={"run rerun": refusal})
        self.assertIsInstance(result, ci_wait.Red)
        self.assertEqual(nf.names(result.failed), "test")
        refused_note = f"{PR} CI red (test), GitHub refused the re-run: run 5 cannot be rerun"
        self.assertEqual(self.told.notes, [(refused_note, False, None)])  # no "re-running once"

    def test_a_re_run_refused_for_one_of_two_runs_is_red(self):
        other = "https://github.com/o/r/actions/runs/6/job/2"
        red = view("aaa", check("lint", "fail", RUN), check("test", "fail", other))
        refusal = RuntimeError("gh run rerun 6 --failed failed: run 6 cannot be rerun")
        result = self.wait([red, MERGED], answers={"run rerun 6": refusal})
        self.assertEqual(nf.names(result.failed), "lint, test")
        self.assertEqual(len(self.github.sent("run rerun")), 2)  # run 5's went through

    def test_a_red_check_is_re_run_once_its_run_has_finished(self):
        red = view("aaa", check("lint", "fail", RUN), check("test", "pending", RUN))
        green = view("aaa", check("lint", "pass", RUN + "0"), check("test", "pass", RUN))
        going = {"workflow_runs": [run(5, "in_progress"), run(6, "completed")]}
        done = {"workflow_runs": [run(5, "completed"), run(6, "completed")]}
        result = self.wait([red, red, green, green, MERGED], answers={RUNS: in_turn(going, done)})
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.github.sent("run rerun"), [("run", "rerun", "5", "--failed")])
        # the re-run waited a look: the run list, then the re-run, on look 2
        looks = [i for i, c in enumerate(self.github.calls) if c[:2] == ("pr", "view")]
        self.assertGreater(self.github.calls.index(("run", "rerun", "5", "--failed")), looks[1])
        self.assertEqual(
            self.told.board[0], "waiting for CI on PR 7 (lint red, its run still going)"
        )
        self.assertEqual(self.told.notes, [(f"{PR} CI red (lint), re-running once", False, None)])

    def test_another_run_still_going_does_not_hold_the_re_run(self):
        red = view("aaa", check("lint", "fail", RUN))
        going = {"workflow_runs": [run(5, "completed"), run(6, "in_progress")]}
        self.wait([red, MERGED], answers={RUNS: going})
        self.assertEqual(self.github.sent("run rerun"), [("run", "rerun", "5", "--failed")])
        self.assertEqual(len(self.github.sent("pr view")), 2)  # re-run on the first look

    def test_a_run_list_that_cant_be_read_still_tries_the_re_run(self):
        unreadable = RuntimeError("gh api failed: HTTP 403: Resource not accessible")
        red = view("aaa", check("lint", "fail", RUN))
        self.wait([red, MERGED], answers={RUNS: unreadable})
        self.assertEqual(self.github.sent("run rerun"), [("run", "rerun", "5", "--failed")])
        self.assertIn("can't read the workflow runs, not waiting for them", self.told.logs[0])

    def test_a_network_drop_on_the_run_list_re_runs_on_the_next_look(self):
        red = view("aaa", check("lint", "fail", RUN))
        self.wait([red, red, MERGED], answers={RUNS: in_turn(DOWN, None)})
        self.assertIn("waiting for GitHub", self.told.logs[0])
        self.assertEqual(self.github.sent("run rerun"), [("run", "rerun", "5", "--failed")])


class StuckPr(Wait):
    """The checks are green and the script merges, but GitHub refuses (a ruleset asks for a
    review, say): the ticket stops at once with GitHub's reason, not the night (#106)."""

    def test_a_refused_merge_stops_its_ticket_at_once_with_githubs_reason(self):
        result = self.wait([GREEN], merges=[refused("Required approving review")])
        self.assertEqual(
            result.reason, f"{PR} not merged: GitHub refused the merge: Required approving review"
        )
        self.assertEqual(result.reason.kind, "unmerged")
        self.assertEqual(len(self.merges()), 1)
        self.assertEqual(
            self.told.notes, [(f"{PR} merge refused: Required approving review", True, "unmerged")]
        )
        self.assertLess(self.clock.now(), 5 * nf.POLL)  # no 12-minute wait

    def test_a_long_refusal_keeps_whole_words(self):
        words = " ".join(f"word{i}" for i in range(200))
        result = self.wait([GREEN], merges=[refused(words)])
        error = result.reason.split("GitHub refused the merge: ", 1)[1]
        self.assertLessEqual(len(error), 300)
        self.assertTrue(error.startswith("…word"), error)
        self.assertTrue(error.endswith("word199"))
        self.assertTrue(set(error[1:].split()) <= set(words.split()))


class NotMergeable(Wait):
    """#196: GitHub refuses a merge as not mergeable before it marks the PR as conflicting:
    that is a conflict, which the ticket rebases, with no gap of its own (#227)."""

    def test_a_not_mergeable_refusal_is_a_conflict(self):
        self.assertEqual(self.wait([GREEN], merges=[refused(NOT_MERGEABLE)]), ci_wait.Conflict())
        self.assertEqual(self.told.notes, [(f"{PR} merge refused: {NOT_MERGEABLE}", True, None)])

    def test_a_pr_behind_its_base_under_strict_rules_rebases(self):
        # #471: gh refuses a PR that must be up to date with its base before it merges
        behind = f"Pull request o/r#7 is not mergeable: {BEHIND}."
        result = self.wait([GREEN], merges=[refused(behind)])
        self.assertEqual(result, ci_wait.Conflict(behind=True))  # no conflict: no rebase try
        self.assertEqual(self.told.notes, [(f"{PR} merge refused: {behind}", True, None)])

    def test_the_merge_mutation_s_out_of_date_refusal_rebases(self):
        out_of_date = "Head branch is out of date. Review and try the merge again."
        result = self.wait([GREEN], merges=[refused(out_of_date)])
        self.assertEqual(result, ci_wait.Conflict(behind=True))


class PolicyBlocked(Wait):
    """#489: a merge a ruleset or branch protection blocks is no conflict: the ticket stops
    with GitHub's reason, and takes no rebase try."""

    def test_a_policy_refusal_stops_with_github_s_reason_and_is_no_conflict(self):
        blocked = f"Pull request o/r#7 is not mergeable: {POLICY}."
        result = self.wait([GREEN], merges=[refused(blocked)])
        self.assertEqual(result.reason.kind, "unmerged")
        self.assertIn(POLICY, result.reason)
        self.assertEqual(self.told.notes, [(f"{PR} merge refused: {blocked}", True, "unmerged")])


class NightPrWait(Wait):
    """#440: the night PR's CI wait (no merge methods) ends green and never merges."""

    def test_green_ends_the_wait_without_a_merge(self):
        result = self.wait([GREEN, GREEN, GREEN], methods=None)
        self.assertEqual(result, ci_wait.Green())
        self.assertEqual(self.merges(), [])

    def test_a_draft_that_conflicts_is_a_conflict(self):
        # a draft's merge state is DRAFT, never DIRTY: GitHub's mergeable says it
        conflicting = {**view("aaa", merge_state="DRAFT"), "mergeable": "CONFLICTING"}
        self.assertEqual(self.wait([conflicting], methods=None), ci_wait.Conflict())

    def test_a_job_skipped_on_a_draft_does_not_block_green(self):
        skipped = {**check("deploy"), "conclusion": "SKIPPED"}
        draft = view("aaa", check("test"), skipped, merge_state="DRAFT")
        self.assertEqual(self.wait([draft] * 3, methods=None), ci_wait.Green())

    def test_a_required_check_that_never_runs_on_a_draft_does_not_block_green(self):
        # a workflow that skips drafts never shows its check: nothing waits for it, since
        # night-flow never merges the night PR
        draft = view("aaa", check("test"), merge_state="DRAFT")
        result = self.wait([draft] * 3, required=["e2e"], methods=None)
        self.assertEqual(result, ci_wait.Green())


class NetworkDrops(Wait):
    """#290: a network drop in the CI wait looks again, until the CI timeout."""

    def test_a_drop_during_the_wait_keeps_waiting_and_the_ticket_merges(self):
        self.assertEqual(self.wait([DOWN, DOWN, GREEN, GREEN, MERGED]), ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)
        self.assertEqual(len(self.told.logs), 2)
        self.assertIn(f"{PR}: GitHub out of reach, waiting for GitHub (", self.told.logs[0])
        self.assertEqual(self.told.board[0], "waiting for GitHub on PR 7")

    def test_a_drop_on_the_merge_call_looks_again_and_finds_it_merged(self):
        # the merge may have gone through before the drop: the next look decides
        result = self.wait([GREEN, GREEN, MERGED], merges=[DOWN])
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.merges()), 1)
        self.assertEqual(self.told.notes, [])  # no "merge refused"

    def test_a_drop_on_the_re_run_re_runs_on_the_next_look(self):
        red = view("aaa", check("test", "fail", RUN))
        green = view("aaa", check("test", "pass", RUN + "0"))
        result = self.wait(
            [red, red, green, green, MERGED], answers={"run rerun": in_turn(DOWN, None)}
        )
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(len(self.github.sent("run rerun")), 2)

    def test_a_drop_that_outlasts_the_ci_timeout_stops_as_slow_ci(self):
        result = self.wait([DOWN])
        self.assertEqual(result.reason.kind, "slow-ci")

    def test_github_down_for_the_whole_outage_wait_stops_the_ticket_as_github_down(self):
        # #447: never slow-ci, whose cleanup would close a PR that may be green
        down = nf.GitHubDown("GitHub didn't answer for 1 h: HTTP 502")
        with self.assertRaises(nf.GitHubDown) as e:
            self.wait([down])
        self.assertEqual(nf.stop_of(e.exception).kind, "github-down")


class PersonDuringNight(Wait):
    """#146: a person's commit or issue edit stops only that ticket."""

    def test_a_foreign_head_on_the_ticket_branch_never_merges(self):
        result = self.wait([view("p", check("test"))], own=["a"])
        self.assertEqual(result.reason.kind, "changed-by-person")
        self.assertIn("its branch has commit p, which night-flow didn't push", result.reason)
        ours = [view("a", check("test"))] * 2 + [MERGED]
        self.assertEqual(self.wait(ours, own=["a"]), ci_wait.Merged())

    def test_an_issue_edited_after_its_ticket_started_stops_it_before_the_merge(self):
        edited = {"issue view 1": {"body": "the ticket, edited"}}
        snapshot = nf.body_hash("the ticket")
        result = self.wait([GREEN], answers=edited, snapshot=snapshot)
        self.assertEqual(result.reason.kind, "edited")
        self.assertIn("the issue changed while the ticket ran", result.reason)
        self.assertEqual(self.merges(), [])
        same = {"issue view 1": {"body": "the ticket"}}
        result = self.wait([GREEN, GREEN, MERGED], answers=same, snapshot=snapshot)
        self.assertEqual(result, ci_wait.Merged())

    def test_the_nights_fix_has_no_issue_to_check(self):
        result = self.wait([GREEN, GREEN, MERGED], issue="night", snapshot="x")
        self.assertEqual(result, ci_wait.Merged())
        self.assertEqual(self.github.sent("issue view"), [])


class FlakyRed(Wait):
    """#248: a red that the one re-run turned green is no CI gap in the report; a red that
    stayed red still is."""

    def report_after_wait(self, after_rerun, ticket):
        folder = nf.NightFolder(night_state({"1": {"title": "a", "pr": PR, **ticket}}))
        say = nf.Say(mock.Mock(), folder, threading.Lock())
        red = view("aaa", check("test", "fail", RUN), check("lint"))
        self.wait([red, *after_rerun])
        for text, warn, kind in self.told.notes:
            say.note(text, warn, kind)
        return folder.path, gaps_of(nf.render_report(folder.path))

    def test_a_red_the_re_run_turned_green_is_no_gap(self):
        green = view("aaa", check("test", "pass", RUN + "0"), check("lint"))
        state, found = self.report_after_wait([green, green, MERGED], {"status": "merged"})
        self.assertNotIn("CI went red on a PR", found)
        self.assertIn("re-running once", (state / "night.log").read_text())

    def test_a_red_that_stayed_red_is_still_a_gap(self):
        red = view("aaa", check("test", "fail", RUN + "0"), check("lint"))
        reason = f"CI still red after 0 fix tries (test): {PR}"
        stopped = {"status": "stopped", "reason": reason, "kind": "ci"}
        _, found = self.report_after_wait([red], stopped)
        self.assertIn(f"- #1: {reason}", found["CI went red on a PR"])


if __name__ == "__main__":
    unittest.main()
