"""The tests' stateful GitHub: what `gh` answers as issues, PRs, checks and merges change, and
each failure mode a test switches on, asked as nf asks it."""

import json
import types
import unittest
from pathlib import Path

import fake_faults as ff
from fake_repo import cloned, commit, git
from fake_team import FakeTeam
from fake_world import FakeWorld
from fakes import FakeClock


class World(unittest.TestCase):
    """A clone of a bare origin with main and night/x, a world over it on a fake clock."""

    def setUp(self):
        _, origin, self.top = cloned(self, {"a.txt": "a\n"}, push=("main", "night/x"))
        self.world = FakeWorld(origin)
        self.clock = FakeClock()
        self.world.clock = self.clock.now

    def gh(self, *args):
        """What `gh args` prints; what it says on stderr as a RuntimeError when it fails."""
        r = self.world.run(args)
        if r.returncode:
            raise RuntimeError(r.stderr)
        return r.stdout

    def json(self, *args):
        return json.loads(self.gh(*args))

    def push(self, branch, files, msg="change"):
        git("checkout", "-q", "-B", branch, "origin/night/x", cwd=self.top)
        commit(self.top, files, msg)
        git("push", "-q", "-f", "origin", f"HEAD:refs/heads/{branch}", cwd=self.top)

    def open_pr(self, branch="ticket/1-a", files=None):
        self.push(branch, files or {"b.txt": "b\n"})
        args = ("pr", "create", "--base", "night/x", "--head", branch, "--title", "t")
        return self.gh(*args, "--body", "b")

    def view(self, url):
        return self.json(
            "pr", "view", url, "--json", "state,mergeStateStatus,headRefOid,statusCheckRollup"
        )

    def done(self, url):
        """`pr view` once every check on the head finished: GitHub shows a run queued, then in
        progress, for a read each."""
        for _ in range(5):
            v = self.view(url)
            if v["statusCheckRollup"] and all(
                c["status"] == "COMPLETED" for c in v["statusCheckRollup"]
            ):
                return v
        raise AssertionError(v)

    def merge(self, url, sha=None):
        sha = sha or self.view(url)["headRefOid"]
        args = ("pr", "merge", url, "--rebase", "--match-head-commit", sha)
        return self.gh(*args)


class State(World):
    def test_a_merge_changes_pr_view_and_moves_the_base_branch(self):
        url = self.open_pr()
        self.assertEqual(self.view(url)["state"], "OPEN")
        self.merge(url)
        self.assertEqual(self.view(url)["state"], "MERGED")
        git("fetch", "-q", "origin", cwd=self.top)
        self.assertEqual(git("show", "origin/night/x:b.txt", cwd=self.top), "b")
        committer = git("log", "-1", "--format=%ce %s", "origin/night/x", cwd=self.top)
        self.assertEqual(committer, "noreply@github.com change")  # a rebase merge, by GitHub

    def test_a_push_makes_checks_show_after_the_lag_queued_then_in_progress(self):
        self.world.lag = {"checks": 2}
        url = self.open_pr()
        rollups = [self.view(url)["statusCheckRollup"] for _ in range(5)]
        self.assertEqual([len(r) for r in rollups], [0, 0, 1, 1, 1])
        seen = [(r[0]["status"], r[0]["conclusion"]) for r in rollups[2:]]
        self.assertEqual(seen, [("QUEUED", None), ("IN_PROGRESS", None), ("COMPLETED", "SUCCESS")])
        self.assertIn("/actions/runs/", rollups[2][0]["detailsUrl"])

    def test_the_run_list_shows_a_run_going_until_its_check_finished(self):
        url = self.open_pr()
        head = self.view(url)["headRefOid"]

        def going():
            path = f"repos/o/app/actions/runs?head_sha={head}&per_page=100&page=1"
            return [r["status"] for r in self.json("api", path)["workflow_runs"]]

        self.assertEqual(going(), ["in_progress"])  # its first read showed it queued
        self.done(url)
        self.assertEqual(going(), ["completed"])

    def test_an_api_path_github_has_no_answer_for_is_a_404(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 404: Not Found"):
            self.json("api", "repos/o/app/no-such-thing")

    def test_a_new_pr_and_a_merge_show_only_after_their_lag(self):
        self.world.lag = {"pr": 1, "merge": 2}
        url = self.open_pr()
        first = self.world.run(("pr", "view", url, "--json", "state"))
        self.assertEqual(first.returncode, 1)
        self.assertIn("Could not resolve to a PullRequest", first.stderr)
        self.merge(url)
        self.assertEqual([self.view(url)["state"] for _ in range(3)], ["OPEN", "OPEN", "MERGED"])

    def test_a_label_added_shows_after_its_lag_and_issues_list_by_label(self):
        self.world.issue(1, labels=["night-flow:tonight"])
        self.world.labels["night-flow:stopped"] = ""
        self.world.lag = {"label": 1}
        self.gh("issue", "edit", "1", "--add-label", "night-flow:stopped")
        labels = [
            [x["name"] for x in self.json("issue", "view", "1", "--json", "labels")["labels"]]
            for _ in range(2)
        ]
        self.assertEqual(
            labels, [["night-flow:tonight"], ["night-flow:tonight", "night-flow:stopped"]]
        )
        listed = self.json(
            "issue", "list", "--label", "night-flow:tonight", "--json", "number", "--limit", "5"
        )
        self.assertEqual(listed, [{"number": 1}])

    def test_a_red_check_turns_green_on_its_re_run(self):
        self.world.red = {"test": 1}
        url = self.open_pr()
        check = self.done(url)["statusCheckRollup"][0]
        self.assertEqual(check["conclusion"], "FAILURE")
        self.gh("run", "rerun", check["detailsUrl"].split("/runs/")[1].split("/")[0], "--failed")
        self.assertEqual(self.view(url)["statusCheckRollup"][0]["status"], "QUEUED")
        self.assertEqual(self.done(url)["statusCheckRollup"][0]["conclusion"], "SUCCESS")

    def test_a_required_check_that_never_reports_blocks_and_refuses_the_merge(self):
        self.world.required = ["test", "deploy"]
        url = self.open_pr()
        self.assertEqual(self.done(url)["mergeStateStatus"], "BLOCKED")
        with self.assertRaisesRegex(
            RuntimeError,
            r"X Pull request o/app#100 is not mergeable: the base branch policy prohibits the "
            r"merge\.",
        ):
            self.merge(url)


class MergeRefusals(World):
    def test_a_pr_behind_its_base_under_strict_rules_is_behind_and_refused(self):
        self.world.strict = True
        first, second = self.open_pr("ticket/1-a"), self.open_pr("ticket/2-b", {"c.txt": "c\n"})
        self.done(first), self.done(second)
        self.merge(first)
        self.assertEqual(self.view(second)["mergeStateStatus"], "BEHIND")
        with self.assertRaisesRegex(
            RuntimeError,
            "is not mergeable: the head branch is not up to date with the base branch",
        ):
            self.merge(second)

    def test_a_conflict_is_dirty_and_refused(self):
        first = self.open_pr("ticket/1-a", {"a.txt": "one\n"})
        second = self.open_pr("ticket/2-b", {"a.txt": "two\n"})
        self.merge(first)
        self.assertEqual(self.view(second)["mergeStateStatus"], "DIRTY")
        with self.assertRaisesRegex(
            RuntimeError, "is not mergeable: the merge commit cannot be cleanly created"
        ):
            self.merge(second)

    def test_a_head_that_moved_is_refused(self):
        url = self.open_pr()
        with self.assertRaisesRegex(RuntimeError, "Head branch was modified"):
            self.merge(url, sha="0" * 40)

    def test_a_ruleset_on_a_branch_blocks_its_pr_whatever_the_checks_say(self):
        self.world.blocked = ("ticket/1-",)
        url = self.open_pr()
        self.assertEqual(self.done(url)["mergeStateStatus"], "BLOCKED")
        with self.assertRaisesRegex(RuntimeError, "the base branch policy prohibits the merge"):
            self.merge(url)

    def test_a_refusal_in_the_race_after_a_clean_look_is_the_mutation_s_graphql_error(self):
        url = self.open_pr()
        self.world.fail("pr merge", ff.RULESET)
        with self.assertRaisesRegex(RuntimeError, "Repository rule violations found"):
            self.merge(url)


class Failures(World):
    def test_a_transient_error_comes_and_goes(self):
        self.world.issue(1)
        self.world.fail("read", ff.SOMETHING_WENT_WRONG, times=2)
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "Something went wrong"):
                self.json("issue", "view", "1", "--json", "number")
        self.assertEqual(self.json("issue", "view", "1", "--json", "number"), {"number": 1})
        self.assertEqual(len(self.world.sent("issue view")), 3)

    def test_an_outage_fails_writes_while_reads_work(self):
        self.world.issue(1)
        self.world.fail("write", ff.SOMETHING_WENT_WRONG, times=None)
        self.assertEqual(self.json("issue", "view", "1", "--json", "number")["number"], 1)
        with self.assertRaises(RuntimeError):
            self.gh("issue", "comment", "1", "--body", "x")
        self.assertEqual(self.world.issues[1]["comments"], [])

    def test_a_write_that_lands_and_still_errors_is_done(self):
        url = self.open_pr()
        self.world.fail("pr merge", ff.BAD_GATEWAY, lands=True)
        with self.assertRaisesRegex(RuntimeError, "HTTP 502"):
            self.merge(url)
        self.assertEqual(self.view(url)["state"], "MERGED")

    def test_a_secondary_limit_holds_until_its_time_passes(self):
        self.world.issue(1)
        self.world.fail("issue comment", ff.SECONDARY_LIMIT, seconds=90)
        for at in (0, 89):
            self.clock.at = at
            with self.assertRaisesRegex(RuntimeError, "secondary rate limit"):
                self.gh("issue", "comment", "1", "--body", "x")
        self.clock.at = 90
        self.gh("issue", "comment", "1", "--body", "x")
        self.assertEqual(len(self.world.issues[1]["comments"]), 1)

    def test_a_deleted_or_transferred_issue_cannot_be_resolved(self):
        self.world.issue(3)
        self.world.delete(3)
        with self.assertRaisesRegex(RuntimeError, "Could not resolve to an issue"):
            self.json("issue", "view", "3", "--json", "number")

    def test_a_fork_whose_gh_repo_has_no_such_branch_refuses_the_pr(self):
        self.world.fork = True
        with self.assertRaisesRegex(RuntimeError, "Head ref must be a branch"):
            self.open_pr()

    def test_a_hung_call_answers_only_once_let_go(self):
        self.world.hang_cap = 0.05
        self.world.fail("pr view", ff.HANG)
        url = self.open_pr()
        with self.assertRaisesRegex(RuntimeError, "request canceled"):
            self.view(url)
        self.assertEqual(self.view(url)["state"], "OPEN")

    def test_every_call_is_recorded_with_its_args(self):
        self.world.issue(1)
        self.gh("issue", "comment", "1", "--body", "x")
        self.assertEqual(
            self.world.sent("issue comment"), [("issue", "comment", "1", "--body", "x")]
        )


class Team(World):
    def test_an_agent_whose_git_fails_answers_blocked_as_an_agent_would(self):
        asked = types.SimpleNamespace(
            ticket=1, worktree=Path(self.top), kind="rebase"
        )  # none goes on
        answer = FakeTeam()(asked)
        self.assertEqual(answer["status"], "blocked")
        self.assertIn("git failed", answer["message"])


if __name__ == "__main__":
    unittest.main()
