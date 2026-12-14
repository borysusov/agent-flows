"""The check before a night: its stops and warnings, from `night-flow check` and `start` alike."""

import contextlib
import datetime
import io
import os
import re
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import CI, FakeGitHub
from fake_launch import FakeLaunch
from fake_repo import cloned, commit, git
from fakes import PLUGIN, fake_board, fix_night, nf, night_of, night_state

ORIGIN = "https://github.com/o/app.git"  # the checkout's origin: the repo gh works on, o/app


def signed_in(*cmd, cwd=None, env=None):
    """`run` where claude is signed in and the checkout's origin is o/app; gh runs only through
    GitHub, which a FakeGitHub answers: new enough and signed in unless told otherwise."""
    if cmd[:1] == ("claude",):
        return '{"loggedIn": true}'
    if cmd == ("git", "remote", "get-url", "origin"):
        return ORIGIN
    raise RuntimeError(f"{' '.join(cmd)} failed")


# GitHub's own workflows: listed by the API, but no workflow file runs a PR's checks (#180)
DYNAMIC = {
    "workflows": [
        {"path": "dynamic/dependabot/dependabot-updates"},
        {"path": "dynamic/pages/pages-build-deployment"},
    ]
}


BLOCKING_RULESET = {
    "id": 7,
    "name": "protect all",
    "target": "branch",
    "enforcement": "active",
    "current_user_can_bypass": "never",
    "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
    "rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}],
}


PF_ASSIGNED = {"issue list": [{"number": 4, "assignees": [{"login": "x"}]}], "api user": "me"}


PF_BLOCKED = {
    "api repos/o/app/rulesets?": [{"id": 7, "target": "branch", "enforcement": "active"}],
    "api repos/o/app/rulesets/7": BLOCKING_RULESET,
}


PF_CASES = (  # name, GitHub's answers, a committed .night-flow.json
    ("no CI", {"api repos/o/app/actions/workflows": DYNAMIC}, False),
    ("assigned issue", PF_ASSIGNED, False),
    ("protection rule", PF_BLOCKED, False),
    ("rule and ignored file", {**PF_BLOCKED, **PF_ASSIGNED}, True),
)


# #205: repo states `check` and `start` must report alike
PF_REPO = {"nameWithOwner": "o/app", "defaultBranchRef": {"name": "master"}}


class PreFlight(unittest.TestCase):
    """#112: one check before the night, before any agent runs or money is spent."""

    def night(self, answers=None, run=signed_in, github=None, **of):
        """Night parts of o/app on GitHub `answers` (or `github`), the night's own (`of`, see
        night_of) as given, whose warnings go to n.warned."""
        github = github or FakeGitHub({"api repos/o/app/actions/workflows": CI, **(answers or {})})
        top = Path(tempfile.mkdtemp())
        n = fix_night(repo="o/app", github=github, launch=FakeLaunch(), **of)
        n.warned = []
        n.say.warn = lambda line, *a, **k: n.warned.append(line)
        n.opener.open = mock.Mock()
        for p in (
            mock.patch.object(nf.process, "run", run),
            mock.patch.object(
                nf.process, "try_run", lambda *c, **k: subprocess.CompletedProcess(c, 0, "", "")
            ),
            mock.patch.object(nf.preflight, "awake_problem", lambda *a: None),
            mock.patch.object(
                nf.preflight, "short_command_problem", lambda *a: None
            ),  # #206 tests it
            mock.patch.object(nf.worktrees, "repo_top", lambda: top),
        ):
            p.start()
            self.addCleanup(p.stop)
        return n

    def stops(self, n):
        with self.assertRaises(SystemExit) as e:
            n.flow.run()
        n.opener.open.assert_not_called()  # nothing pushed, no queue read
        self.assertEqual(n.agent_runs.launch.calls, [])
        return str(e.exception).splitlines()

    def test_only_githubs_own_workflows_stops(self):
        (line,) = self.stops(self.night({"api repos/o/app/actions/workflows": DYNAMIC}))
        self.assertIn("no CI in this repo", line)
        self.assertIn("add a workflow that runs on pull requests", line)
        self.assertEqual(
            len(
                nf.ci_workflow_files(
                    "o/app", FakeGitHub({"api repos/o/app/actions/workflows": DYNAMIC})
                )
            ),
            0,
        )
        self.assertEqual(
            len(
                nf.ci_workflow_files("o/app", FakeGitHub({"api repos/o/app/actions/workflows": CI}))
            ),
            1,
        )

    def test_claude_signed_out_stops_before_any_agent(self):
        def out(*cmd, **k):
            return '{"loggedIn": false}' if cmd[0] == "claude" else signed_in(*cmd, **k)

        (line,) = self.stops(self.night(run=out))
        self.assertIn("claude -p is not signed in", line)

    def test_an_old_gh_stops_and_says_how_to_update(self):
        (line,) = self.stops(self.night({"--version": "gh version 2.4.0 (2022-01-01)"}))
        self.assertIn("gh 2.4.0 is older than 2.94.0", line)
        self.assertIn("Update it", line)
        self.assertIsNone(nf.gh_version_problem("gh version 2.94.0 (2026-06-10)"))
        self.assertIn("older", nf.gh_version_problem("gh version 2.93.0 (2026-05-27)"))

    def test_a_ruleset_that_blocks_the_night_stops_it(self):
        answers = {
            "api repos/o/app/rulesets?": [{"id": 7, "target": "branch", "enforcement": "active"}]
        }
        (line,) = self.stops(
            self.night({**answers, "api repos/o/app/rulesets/7": BLOCKING_RULESET})
        )
        self.assertIn('the ruleset "protect all" on night/2026-12-06 blocks merging', line)

    def test_a_tag_ruleset_on_the_start_tag_stops_it(self):
        tag = {
            **BLOCKING_RULESET,
            "target": "tag",
            "conditions": {"ref_name": {"include": ["refs/tags/night-*"]}},
            "rules": [{"type": "creation"}],
        }
        answers = {
            "api repos/o/app/rulesets?": [{"id": 7, "target": "tag", "enforcement": "active"}]
        }
        (line,) = self.stops(self.night({**answers, "api repos/o/app/rulesets/7": tag}))
        self.assertIn("on night-start-2026-12-06 blocks creating it", line)

    def test_rulesets_the_night_can_live_with_dont_stop_it(self):
        cases = {
            "bypass": {**BLOCKING_RULESET, "current_user_can_bypass": "always"},
            "elsewhere": {
                **BLOCKING_RULESET,
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"]}},
            },
            "checks only": {
                **BLOCKING_RULESET,
                "rules": [{"type": "required_status_checks", "parameters": {}}],
            },
            "excluded": {
                **BLOCKING_RULESET,
                "conditions": {
                    "ref_name": {"include": ["~ALL"], "exclude": ["refs/heads/night/**"]}
                },
            },
            "evaluate": {**BLOCKING_RULESET, "enforcement": "evaluate"},
        }
        for why, ruleset in cases.items():
            listed = [{"id": 7, "target": "branch", "enforcement": ruleset["enforcement"]}]
            github = FakeGitHub(
                {"api repos/o/app/rulesets?": listed, "api repos/o/app/rulesets/7": ruleset}
            )
            found = nf.rule_lines(
                "o/app", "night/2026-12-06", "night-start-x", "main", ["rebase"], github
            )
            self.assertEqual(found, ([], []), why)

    def ruleset_lines(self, include, *rules, methods=("rebase", "squash"), **fields):
        """rule_lines' (stops, warnings) for one active ruleset on branches `include` with
        `rules` (a type, or a full rule), its other `fields` as given."""
        ruleset = {
            **BLOCKING_RULESET,
            "conditions": {"ref_name": {"include": include, "exclude": []}},
            "rules": [r if isinstance(r, dict) else {"type": r} for r in rules],
            **fields,
        }
        listed = [{"id": 7, "target": "branch", "enforcement": "active"}]
        github = FakeGitHub(
            {"api repos/o/app/rulesets?": listed, "api repos/o/app/rulesets/7": ruleset}
        )
        return nf.rule_lines(
            "o/app", "night/2026-12-06", "night-start-x", "main", list(methods), github
        )

    def test_a_ruleset_that_blocks_ticket_branches_stops_the_night(self):
        # #472: the script creates and pushes ticket branches, and agents' commits are unsigned:
        # each ticket would stop at its push after its agents ran
        (line,), _ = self.ruleset_lines(["refs/heads/ticket/**"], "creation")
        self.assertIn('the ruleset "protect all" on ticket/** blocks creating them', line)
        self.assertIn("exclude ticket/** and review-fix/** from it", line)
        (line,), _ = self.ruleset_lines(["refs/heads/review-fix/**"], "required_signatures")
        self.assertIn("on review-fix/** blocks pushing the agents' unsigned commits", line)

    def test_force_pushes_blocked_on_ticket_branches_only_warn(self):
        # a common rule on every branch: only a ticket that rebases after its first push stops
        stops, (line,) = self.ruleset_lines(["~ALL"], "non_fast_forward")
        self.assertEqual(stops, [])
        self.assertIn('the ruleset "protect all" on ticket/** and review-fix/** blocks', line)
        self.assertIn("a ticket that rebases after its first push stops", line)

    def test_required_signatures_stop_a_rebase_merge_but_not_a_squash_one(self):
        # GitHub can't sign a rebase merge, and a merge commit brings the agents' unsigned
        # commits; a squash merge is a commit GitHub signs
        stops, _ = self.ruleset_lines(["refs/heads/night/**"], "required_signatures")
        (line,) = stops
        self.assertIn("on night/2026-12-06 blocks", line)
        for methods in (("merge",), ("rebase", "squash", "merge")):
            stops, _ = self.ruleset_lines(["~ALL"], "required_signatures", methods=methods)
            self.assertEqual(len(stops), 2, methods)  # the night branch, the night's own
        stops, _ = self.ruleset_lines(["~ALL"], "required_signatures", methods=("squash",))
        (line,) = stops
        self.assertIn('"protect all" on ticket/** and review-fix/** blocks pushing', line)

    def test_force_pushes_blocked_on_night_branches_change_nothing(self):
        # the night never force-pushes its own branch
        self.assertEqual(self.ruleset_lines(["refs/heads/night/**"], "non_fast_forward"), ([], []))

    def test_a_ruleset_the_user_is_exempt_from_changes_nothing(self):
        found = self.ruleset_lines(["~ALL"], "creation", current_user_can_bypass="exempt")
        self.assertEqual(found, ([], []))

    def test_rulesets_github_wont_list_change_nothing(self):
        for error in ("HTTP 403: Resource not accessible", "HTTP 404: Not Found"):
            github = FakeGitHub(
                {"api repos/o/app/rulesets?": RuntimeError(f"gh api failed: {error}")}
            )
            found = nf.rule_lines("o/app", "night/x", "night-start-x", "main", ["rebase"], github)
            self.assertEqual(found, ([], []), error)

    def test_strict_up_to_date_checks_on_the_night_branch_warn_and_dont_stop(self):
        # #471: each merge leaves the other PRs behind; they rebase and wait for CI again
        strict = {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "test"}],
            },
        }
        answers = {
            "api repos/o/app/rulesets?": [{"id": 7, "target": "branch", "enforcement": "active"}],
            "api repos/o/app/rulesets/7": {**BLOCKING_RULESET, "rules": [strict]},
        }
        n = self.night(answers)
        n.opener.preflight()
        (line,) = [w for w in n.warned if "up to date" in w]
        self.assertIn("night/2026-12-06", line)
        self.assertIn("rebases", line)
        loose = {**strict, "parameters": {"strict_required_status_checks_policy": False}}
        self.assertEqual(self.ruleset_lines(["~ALL"], loose), ([], []))

    def test_classic_protection_is_read_once_for_its_stops_and_warnings(self):
        rules = {
            "nodes": [
                {"pattern": "night/**", "requiresStrictStatusChecks": True},
                {"pattern": "night/*", "requiresApprovingReviews": True},
            ]
        }
        graphql = {"data": {"repository": {"branchProtectionRules": rules}}}
        n = self.night({"api graphql": graphql})
        (stop,) = self.stops(n)
        self.assertIn('branch protection "night/*" on night/2026-12-06 blocks merging', stop)
        self.assertEqual(len(n.github.sent("api graphql")), 1)
        _, (warning,) = nf.protection_lines(
            "o/app", "night/2026-12-06", FakeGitHub({"api graphql": graphql})
        )
        self.assertIn(
            'branch protection "night/**" on night/2026-12-06 requires branches to be up to date',
            warning,
        )

    def test_classic_protection_on_night_branches_stops_it(self):
        rules = {"nodes": [{"pattern": "night/*", "requiresApprovingReviews": True}]}
        graphql = {"data": {"repository": {"branchProtectionRules": rules}}}
        (line,) = self.stops(self.night({"api graphql": graphql}))
        self.assertIn('branch protection "night/*" on night/2026-12-06 blocks merging', line)
        main_only = {"nodes": [{"pattern": "main", "requiresApprovingReviews": True}]}
        github = FakeGitHub(
            {"api graphql": {"data": {"repository": {"branchProtectionRules": main_only}}}}
        )
        self.assertEqual(nf.protection_lines("o/app", "night/2026-12-06", github), ([], []))
        # #184: in a classic rule `*` stops at a slash, as on GitHub
        star = {"nodes": [{"pattern": "*", "requiresApprovingReviews": True}]}
        github = FakeGitHub(
            {"api graphql": {"data": {"repository": {"branchProtectionRules": star}}}}
        )
        self.assertEqual(nf.protection_lines("o/app", "night/2026-12-06", github), ([], []))
        unreadable = FakeGitHub({"api graphql": RuntimeError("HTTP 403")})
        self.assertEqual(nf.protection_lines("o/app", "night/2026-12-06", unreadable), ([], []))

    def test_every_stop_at_once_one_line_each(self):
        def out(*cmd, **k):
            return '{"loggedIn": false}'

        answers = {
            "--version": "gh version 2.0.0",
            "api repos/o/app/rulesets?": [{"id": 7, "target": "branch", "enforcement": "active"}],
        }
        lines = self.stops(
            self.night({**answers, "api repos/o/app/rulesets/7": BLOCKING_RULESET}, run=out)
        )
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(x.startswith("STOP: ") for x in lines))

    def test_an_unreadable_default_branch_stops_the_start(self):
        with self.assertRaises(SystemExit) as e:
            nf.default_branch({"nameWithOwner": "o/app"})
        self.assertIn("can't read the repo's default branch", str(e.exception))
        self.assertEqual(nf.default_branch({"defaultBranchRef": {"name": "master"}}), "master")

    def test_each_warning_is_one_line_and_the_night_goes_on(self):
        n = self.night()
        with (
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}),
            mock.patch.object(
                nf.preflight, "awake_problem", lambda *a: "nothing keeps this machine awake tonight"
            ),
            mock.patch.object(
                nf.preflight,
                "workflow_texts",
                lambda ref, show: [("ci.yml", "on: pull_request\n")],
            ),
        ):
            n.opener.preflight()
        self.assertEqual(len(n.warned), 2, n.warned)
        self.assertIn("ANTHROPIC_API_KEY is set", n.warned[0])
        self.assertIn("nothing keeps this machine awake", n.warned[1])

    MAIN_ONLY = "on:\n  pull_request:\n    branches: [main]\n"

    def test_which_workflows_run_on_a_night_pr(self):
        base = "night/2026-12-06"
        yes = [
            "on: [push, pull_request]\n",
            "on: pull_request\n",
            "on:\n  pull_request:\n  push:\n",
            "on:\n  pull_request:\n    branches: ['night/**']\n",
            "on:\n  pull_request:\n    branches:\n      - main\n      - 'night/**'\n",
            "on:\n  pull_request:\n    branches-ignore: [release/*]\n",
            "on:\n  - push\n  - pull_request\n",
        ]
        no = [
            "on: push\n",
            "on:\n  pull_request:\n    branches: [main]\n",
            "on:\n  pull_request:\n    branches-ignore: ['night/**']\n",
            "on:\n  pull_request_target:\n",
        ]
        for text in yes:
            self.assertTrue(nf.runs_on_night_prs([text], base), text)
        for text in no:
            self.assertFalse(nf.runs_on_night_prs([text], base), text)

    def test_which_workflows_count_as_ci(self):
        # #238: a push trigger that covers ticket/** branches runs on every ticket push
        base = "night/2026-12-06"
        yes = [
            "on: push\n",
            "on: [push]\n",
            "on:\n  - push\n",
            "on:\n  push:\n",
            "on:\n  push:\n    branches: ['**']\n",
            "on:\n  push:\n    branches: ['ticket/**']\n",
            "on:\n  push:\n    branches:\n      - main\n      - 'ticket/*'\n",
            "on:\n  push:\n    branches-ignore: [main]\n",
            "on:\n  push:\n    paths: ['src/**']\n",
            "on:\n  pull_request:\n    branches: ['night/**']\n",
        ]
        no = [
            "on:\n  push:\n    branches: [main]\n",
            "on:\n  push:\n    branches-ignore: ['ticket/**']\n",
            "on:\n  push:\n    branches: ['**', '!ticket/**']\n",
            "on:\n  push:\n    tags: ['v*']\n",
            "on:\n  pull_request:\n    branches: [main]\n",
            "on: workflow_dispatch\n",
        ]
        for text in yes:
            self.assertEqual(nf.ci_files([("ci.yml", text)], base), ["ci.yml"], text)
        for text in no:
            self.assertEqual(nf.ci_files([("ci.yml", text)], base), [], text)

    def test_start_counts_a_push_workflow_as_ci_and_names_it(self):
        # #238: on: push runs on each ticket branch: the night starts and names what counts
        n = self.night()
        files = [("main.yml", self.MAIN_ONLY), ("push.yml", "on: push\n")]
        logged = []
        n.say.log = lambda msg, *a, **k: logged.append(msg)
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files):
            n.opener.preflight()
        self.assertFalse([x for x in n.warned if "no CI" in x], n.warned)
        self.assertIn("CI: push.yml", logged)

    def test_tickets_assigned_to_someone_else_warn_and_the_night_goes_on(self):
        issues = [
            {"number": 1, "assignees": [{"login": "other"}]},
            {"number": 2, "assignees": [{"login": "me"}]},
            {"number": 3, "assignees": []},
        ]
        self.assertEqual(
            nf.assigned_elsewhere(issues, "me"),
            ["#1 won't start: assigned to other"],
        )

    def test_check_prints_what_start_would_say_without_starting(self):
        def answers(blocked):
            listed = [{"id": 7, "target": "branch", "enforcement": "active"}]
            return {
                "repo view": {"nameWithOwner": "o/app", "defaultBranchRef": {"name": "master"}},
                "api repos/o/app/rulesets?": listed if blocked else [],
                "api repos/o/app/rulesets/7": BLOCKING_RULESET,
                "api repos/o/app/actions/workflows": CI,
                "issue list": [{"number": 4, "assignees": [{"login": "x"}]}],
                "api user": "me",
            }

        for blocked, code in ((True, 1), (False, 0)):
            github = FakeGitHub(answers(blocked))
            out = io.StringIO()
            with (
                mock.patch.object(nf.process, "run", signed_in),
                mock.patch.object(
                    nf.process, "try_run", lambda *c, **k: subprocess.CompletedProcess(c, 0, "", "")
                ),
                mock.patch.object(nf.worktrees, "repo_top", lambda: Path(tempfile.mkdtemp())),
                mock.patch.object(
                    nf.settings, "load_config", lambda *a, **k: (dict(nf.DEFAULTS), {})
                ),
                mock.patch.object(nf.preflight, "awake_problem", lambda *a: None),
                contextlib.redirect_stdout(out),
            ):
                self.assertEqual(nf.command(["night-flow", "check"], github), code)
            lines = out.getvalue().splitlines()
            self.assertIn("WARNING: #4 won't start: assigned to x", lines)
            self.assertFalse([x for x in lines if "tests run" in x], lines)  # #262: none here
            if blocked:
                stops = [x for x in lines if x.startswith("STOP: ")]
                self.assertTrue(stops[0].startswith('STOP: the ruleset "protect all"'), lines)
            else:
                self.assertEqual(lines[-1], "ready: a night would start from master")
            sent = [" ".join(c) for c in github.calls]
            self.assertFalse(any("--method" in c or "pr create" in c for c in sent))

    def test_check_warns_about_an_ignored_repo_or_laptop_file(self):
        """#203: settings come only from this repo's file under ~/.night-flow."""
        root = Path(tempfile.mkdtemp())
        top, home = root / "repo", root / "home"
        top.mkdir()
        (home / ".night-flow").mkdir(parents=True)
        (top / ".night-flow.json").write_text('{"cap": 3}')
        (home / ".night-flow" / "config.json").write_text('{"cap": 4}')
        github = FakeGitHub(
            {
                "repo view": {"nameWithOwner": "o/app", "defaultBranchRef": {"name": "main"}},
                "api repos/o/app/rulesets?": [],
                "api repos/o/app/actions/workflows": CI,
                "issue list": [],
            }
        )
        out = io.StringIO()
        with (
            mock.patch.object(nf.process, "run", signed_in),
            mock.patch.object(
                nf.process, "try_run", lambda *c, **k: subprocess.CompletedProcess(c, 0, "", "")
            ),
            mock.patch.object(nf.worktrees, "repo_top", lambda: top),
            mock.patch.object(nf.preflight, "awake_problem", lambda *a: None),
            mock.patch.object(nf.Path, "home", lambda: home),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.command(["night-flow", "check"], github), 0)
        warned = [x for x in out.getvalue().splitlines() if "is ignored" in x]
        self.assertEqual(len(warned), 2, out.getvalue())
        self.assertTrue(all(x.startswith("WARNING: ") for x in warned), warned)
        self.assertIn(str(top / ".night-flow.json"), warned[0])
        self.assertIn(str(home / ".night-flow" / "config.json"), warned[1])

    def same_repo(self, answers, ignored):
        """A fake repo checkout and home for one case; return (top, home, github, cfg)."""
        root = Path(tempfile.mkdtemp())
        top, home = root / "repo", root / "home"
        top.mkdir()
        home.mkdir()
        if ignored:
            (top / ".night-flow.json").write_text('{"cap": 3}')
        github = FakeGitHub(
            {"repo view": PF_REPO, "api repos/o/app/actions/workflows": CI, **answers}
        )
        return top, home, github, dict(nf.DEFAULTS)

    def check_lines(self, top, home, github, cfg):
        """`night-flow check`'s STOP and WARNING lines."""
        out = io.StringIO()
        with (
            mock.patch.object(nf.process, "run", signed_in),
            mock.patch.object(
                nf.process, "try_run", lambda *c, **k: subprocess.CompletedProcess(c, 0, "", "")
            ),
            mock.patch.object(nf.worktrees, "repo_top", lambda: top),
            mock.patch.object(nf.settings, "load_config", lambda *a, **k: (cfg, {})),
            mock.patch.object(nf.preflight, "awake_problem", lambda *a: None),
            mock.patch.object(
                nf.preflight, "short_command_problem", lambda *a: None
            ),  # as start_lines
            mock.patch.object(nf.Path, "home", lambda: home),
            contextlib.redirect_stdout(out),
        ):
            nf.command(["night-flow", "check"], github)
        return [x for x in out.getvalue().splitlines() if x.startswith(("STOP: ", "WARNING: "))]

    def start_lines(self, top, home, github, cfg):
        """`night-flow start`'s STOP and WARNING lines, and whether it went on past them."""
        n = self.night(
            github=github,
            default="master",
            date=datetime.date.today().isoformat(),  # check's night is today's
            methods=nf.merge_methods(PF_REPO),
            **cfg,
        )
        n.opener.protection = mock.Mock(side_effect=AssertionError("went on"))
        with (
            mock.patch.object(nf.worktrees, "repo_top", lambda: top),
            mock.patch.object(nf.Path, "home", lambda: home),
        ):
            try:
                n.flow.run()
            except SystemExit as e:  # a stop: nothing pushed, no ticket started
                n.opener.open.assert_not_called()
                self.assertEqual(n.agent_runs.launch.calls, [])
                return str(e).splitlines() + n.warned, False
            except AssertionError:  # past the preflight: the night opened
                n.opener.open.assert_called_once()
        return n.warned, True

    def test_check_and_start_give_the_same_stops_and_warnings(self):
        # #205: one preflight; check prints it, start prints it and exits on a stop
        for name, answers, ignored in PF_CASES:
            with self.subTest(name):
                case = self.same_repo(answers, ignored)
                checked = self.check_lines(*case)
                started, went_on = self.start_lines(*case)
                self.assertEqual(sorted(checked), sorted(started))
                self.assertEqual(went_on, not any(x.startswith("STOP: ") for x in checked))
                self.assertTrue(checked)
                if answers is PF_ASSIGNED:  # the assigned warning comes once, from preflight
                    assigned = [x for x in started if "assigned to x" in x]
                    self.assertEqual(assigned, ["WARNING: #4 won't start: assigned to x"])

    def test_check_and_start_stop_with_one_line_on_a_repo_without_ci_on_night_prs(self):
        # #262: a night needs CI; with none on night PRs nothing starts and nothing runs here
        main_only = "on:\n  pull_request:\n    branches: [main]\n"
        push_main = "on:\n  push:\n    branches: [main]\n"
        add = "add a workflow that runs on pull requests"
        edit = "in ci.yml, add 'night/**' to `branches:`"  # #291
        for name, answers, files, fix in (
            ("no workflow", {"api repos/o/app/actions/workflows": DYNAMIC}, [], add),
            ("CI only on PRs into main", {}, [("ci.yml", main_only)], edit),
            ("CI only on pushes to main", {}, [("ci.yml", push_main)], add),
        ):
            with self.subTest(name):
                top, home, github, cfg = self.same_repo(answers, False)
                ran = []
                (top / "package.json").write_text('{"scripts": {"test": "jest"}}')
                with (
                    mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show, f=files: f),
                    mock.patch.object(
                        nf.process, "run_command", lambda *a, r=ran, **k: r.append(a) or (0, "")
                    ),
                ):
                    checked = self.check_lines(top, home, github, cfg)
                    started, went_on = self.start_lines(top, home, github, cfg)
                self.assertFalse(went_on)
                self.assertEqual(sorted(checked), sorted(started))
                (stop,) = [x for x in checked if x.startswith("STOP: ")]
                self.assertIn(fix, stop)
                self.assertFalse([x for x in checked if "no CI" in x and x != stop], checked)
                self.assertEqual(ran, [])

    def test_a_gating_check_red_on_the_default_branch_stops_check_and_start(self):
        # #381: every ticket would run, then stop at the CI wait with nothing merged
        answers = {
            "run list": [
                {"databaseId": 9, "headSha": "abc", "status": "completed", "conclusion": "failure"}
            ],
            "run view 9": {
                "jobs": [
                    {"name": "test", "conclusion": "failure"},
                    {"name": "lint", "conclusion": "success"},
                ]
            },
        }
        case = self.same_repo(answers, False)
        checked = self.check_lines(*case)
        started, went_on = self.start_lines(*case)
        self.assertFalse(went_on)
        self.assertEqual(sorted(checked), sorted(started))
        (stop,) = [x for x in checked if x.startswith("STOP: ")]
        self.assertIn('"test"', stop)
        self.assertIn("master", stop)
        self.assertIn("no ticket can merge while it's red", stop)
        self.assertNotIn("lint", stop)

    def test_a_red_run_on_an_older_commit_doesnt_stop_the_night(self):
        # the latest commit's run still goes: the red one is an older commit's, maybe fixed
        answers = {
            "run list": [
                {"databaseId": 2, "headSha": "new", "status": "in_progress", "conclusion": ""},
                {"databaseId": 1, "headSha": "old", "status": "completed", "conclusion": "failure"},
            ],
            "run view 1": {"jobs": [{"name": "test", "conclusion": "failure"}]},
            "run view 2": {"jobs": [{"name": "test", "conclusion": None}]},
        }
        case = self.same_repo(answers, False)
        self.assertEqual([x for x in self.check_lines(*case) if x.startswith("STOP: ")], [])
        (args,) = case[2].sent("run list")
        self.assertNotIn("--status", args)  # the latest commit's runs, done or not

    def test_the_preflight_gives_what_fails_on_the_default_branch_from_one_read(self):
        answers = {
            "run list": [
                {
                    "databaseId": 9,
                    "headSha": "abc",
                    "status": "completed",
                    "conclusion": "failure",
                    "workflowName": "Deploy",
                }
            ],
            "run view 9": {"jobs": [{"name": "ship", "conclusion": "failure"}]},
        }
        top, home, github, cfg = self.same_repo(answers, False)
        of = nf.PreflightOf("o/app", "2026-12-06", "master", cfg, ["rebase"], top, home)
        with mock.patch.object(nf.process, "try_run", lambda *c, **k: None):
            found = nf.run_preflight(of, github, signed_in)
        self.assertEqual(found.known, [("ship", "failure")])
        self.assertEqual(len(github.sent("run list")), 1)

    def test_a_red_status_outside_the_gate_doesnt_stop_the_night(self):
        # #381: a red commit status nothing waits for (Codecov) holds no merge; one in
        # requiredChecks does
        answers = {
            "api repos/o/app/commits/master/status": {
                "statuses": [{"context": "codecov/patch", "state": "failure"}]
            },
        }
        top, home, github, cfg = self.same_repo(answers, False)
        self.assertEqual(
            [x for x in self.check_lines(top, home, github, cfg) if x.startswith("STOP: ")], []
        )
        cfg["requiredChecks"] = ["codecov/patch"]
        (stop,) = [x for x in self.check_lines(top, home, github, cfg) if x.startswith("STOP: ")]
        self.assertIn('"codecov/patch"', stop)

    def red_runs(self, runs, files=None, checks=None, cfg=None):
        """`night-flow check`'s STOP lines when master's latest CI is `runs` ((workflow name,
        run conclusion, jobs) triples, jobs as {name: conclusion}), its workflow `files`
        ((name, text) pairs, ci.yml "CI" and deploy.yml "Deploy" listed by the API), its
        `checks` other apps' check runs, and `cfg` settings over the defaults."""
        answers = {
            "api repos/o/app/actions/workflows": {
                "workflows": [
                    {"path": ".github/workflows/ci.yml", "name": "CI"},
                    {"path": ".github/workflows/deploy.yml", "name": "Deploy"},
                ]
            },
            "run list": [
                {
                    "databaseId": i,
                    "headSha": "abc",
                    "status": "completed",
                    "conclusion": c,
                    "workflowName": w,
                }
                for i, (w, c, _) in enumerate(runs)
            ],
            **{
                f"run view {i}": {"jobs": [{"name": n, "conclusion": c} for n, c in j.items()]}
                for i, (_, _, j) in enumerate(runs)
            },
            "api repos/o/app/commits/master/check-runs": {"check_runs": checks or []},
        }
        top, home, github, base = self.same_repo(answers, False)
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files or []):
            lines = self.check_lines(top, home, github, {**base, **(cfg or {})})
        return [x for x in lines if x.startswith("STOP: ")]

    def test_a_red_workflow_that_never_runs_on_a_night_pr_doesnt_stop_the_night(self):
        # #381: a red deploy on pushes to master gates no night PR
        files = [
            ("ci.yml", "on:\n  pull_request:\n"),
            ("deploy.yml", "on:\n  push:\n    branches: [master]\n"),
        ]
        runs = [("Deploy", "failure", {"ship": "failure"}), ("CI", "success", {"test": "success"})]
        self.assertEqual(self.red_runs(runs, files), [])
        runs[1] = ("CI", "failure", {"test": "failure"})
        (stop,) = self.red_runs(runs, files)
        self.assertIn('"test"', stop)

    def test_a_cancelled_run_on_the_default_branch_doesnt_stop_the_night(self):
        # #381: a run a newer push cancelled says nothing about the code
        self.assertEqual(self.red_runs([("CI", "cancelled", {"test": "cancelled"})]), [])

    def test_another_apps_red_check_named_in_required_checks_stops_the_night(self):
        # #381, #382: a CircleCI check run gates when requiredChecks names it
        circle = {
            "name": "ci/circle",
            "status": "completed",
            "conclusion": "failure",
            "app": {"slug": "circleci-checks"},
        }
        self.assertEqual(self.red_runs([], checks=[circle]), [])
        (stop,) = self.red_runs([], checks=[circle], cfg={"requiredChecks": ["ci/circle"]})
        self.assertIn('"ci/circle"', stop)

    def test_a_default_branch_whose_ci_cant_be_read_doesnt_stop_the_night(self):
        # #381: a stop never comes from a GitHub error
        case = self.same_repo({"run list": RuntimeError("HTTP 502")}, False)
        self.assertEqual([x for x in self.check_lines(*case) if x.startswith("STOP: ")], [])

    def test_check_and_start_say_nothing_about_a_taken_fixed_e2e_port(self):
        # #263: no port check before the night either
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen()
        self.addCleanup(server.close)
        port = server.getsockname()[1]
        top, home, github, cfg = self.same_repo({}, False)
        (top / "playwright.config.ts").write_text(f"baseURL: 'http://localhost:{port}'")
        for lines in (
            self.check_lines(top, home, github, cfg),
            self.start_lines(top, home, github, cfg)[0],
        ):
            self.assertEqual([x for x in lines if re.search(r"\bport\b", x, re.I)], [], lines)

    def machine(self, installed=True, on_path=True, gh_auth=True, env=None, **fake):
        """`night-flow check` on a fake machine (#206); return (exit code, its lines, the GitHub
        calls). `installed`: ~/.local/bin/night-flow exists; `on_path`: the owner's login
        shell finds it; `gh_auth`: `gh auth status` passes. `fake`: GitHub's `answers` and
        the `workflows` it lists (one CI workflow), and `cfg`, settings over the defaults."""
        answers, cfg = fake.get("answers") or {}, fake.get("cfg") or {}
        root = Path(tempfile.mkdtemp())
        top, home = root / "repo", root / "home"
        top.mkdir()
        if installed:
            (home / ".local" / "bin").mkdir(parents=True)
            (home / ".local" / "bin" / "night-flow").write_text("#!/bin/sh\n")
        github = FakeGitHub(
            {
                "repo view": PF_REPO,
                "api repos/o/app/rulesets?": [],
                "api repos/o/app/actions/workflows": fake.get("workflows", CI),
                "issue list": [],
                **({} if gh_auth else {"auth status": RuntimeError("not logged in")}),
                **answers,
            }
        )

        def try_run(*cmd, **k):
            found = "command -v night-flow" not in cmd or on_path
            return subprocess.CompletedProcess(cmd, 0 if found else 1, "", "")

        out = io.StringIO()
        with (
            mock.patch.object(nf.process, "run", signed_in),
            mock.patch.object(nf.process, "try_run", try_run),
            mock.patch.object(nf.worktrees, "repo_top", lambda: top),
            mock.patch.object(
                nf.settings, "load_config", lambda *a, **k: ({**nf.DEFAULTS, **cfg}, {})
            ),
            mock.patch.object(nf.preflight, "awake_problem", lambda *a: None),
            mock.patch.object(nf.Path, "home", lambda: home),
            mock.patch.dict(os.environ, env or {}),
            contextlib.redirect_stdout(out),
        ):
            for key in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
                if key not in (env or {}):
                    os.environ.pop(key, None)
            code = nf.command(["night-flow", "check"], github)
        return code, out.getvalue().splitlines(), [" ".join(c) for c in github.calls]

    def test_check_prints_a_line_for_each_machine_check(self):
        # #206: what prep checked by hand, in one command
        code, lines, _ = self.machine()
        self.assertEqual(code, 0)
        self.assertIn("short command: `night-flow` runs in your terminal", lines)
        self.assertIn("gh: signed in", lines)
        self.assertIn("CI: 1 GitHub Actions workflow", lines)
        token = [x for x in lines if x.startswith("token: ")]
        self.assertEqual(len(token), 1, lines)
        self.assertIn("claude setup-token", token[0])
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", token[0])
        _, lines, _ = self.machine(env={"CLAUDE_CODE_OAUTH_TOKEN": "t"})
        self.assertIn(
            "token: CLAUDE_CODE_OAUTH_TOKEN is set, so a long night stays signed in", lines
        )

    def test_check_names_the_workflows_that_count_as_ci(self):
        # #238: which workflow files run on a ticket push or a night PR
        files = [
            ("ci.yml", "on:\n  push:\n    branches: ['ticket/**']\n"),
            ("deploy.yml", "on:\n  push:\n    branches: [main]\n"),
            ("pr.yml", "on: pull_request\n"),
        ]
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files):
            _, lines, _ = self.machine()
        self.assertIn("CI: ci.yml, pr.yml", lines)
        self.assertFalse([x for x in lines if "no CI" in x], lines)
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files[1:2]):
            _, lines, _ = self.machine()
        self.assertFalse([x for x in lines if x.startswith("CI: ")], lines)
        self.assertTrue([x for x in lines if x.startswith("STOP: no CI on night PRs")], lines)

    def ci_stop(self, files):
        """`night-flow check`'s one STOP line about CI on a repo with the workflow `files`."""
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files):
            _, lines, _ = self.machine()
        (stop,) = [x for x in lines if x.startswith("STOP: ") and "CI" in x]
        return stop

    def test_a_branches_filter_that_leaves_out_night_prs_names_its_file(self):
        # #291: a one-line edit to the workflow there is, not a second workflow
        stop = self.ci_stop(
            [
                ("ci.yml", "on:\n  pull_request:\n    branches: [main]\n"),
                ("deploy.yml", "on:\n  push:\n    branches: [main]\n"),
            ]
        )
        self.assertIn("in ci.yml, add 'night/**' to `branches:` under pull_request", stop)
        self.assertNotIn("deploy.yml", stop)
        self.assertNotIn("add a workflow", stop)

    def test_a_branches_ignore_pattern_that_matches_night_prs_is_named(self):
        # #291
        ignore = "on:\n  pull_request:\n    branches-ignore: [release/*, 'night/*']\n"
        stop = self.ci_stop([("pr.yaml", ignore)])
        self.assertIn("in pr.yaml, remove 'night/*' from `branches-ignore:`", stop)
        self.assertNotIn("release/*", stop)

    def test_a_negated_branches_pattern_that_matches_night_prs_is_named(self):
        # #291: adding 'night/**' alone wouldn't help
        stop = self.ci_stop([("ci.yml", "on:\n  pull_request:\n    branches: ['**', '!n*/**']\n")])
        self.assertIn("in ci.yml, remove '!n*/**' from `branches:`", stop)
        self.assertNotIn("add 'night/**'", stop)

    def test_every_workflow_whose_filter_leaves_out_night_prs_is_named(self):
        # #291
        main_only = "on:\n  pull_request:\n    branches: [main]\n"
        stop = self.ci_stop([("a.yml", main_only), ("b.yml", main_only)])
        self.assertIn("in a.yml, add 'night/**' to `branches:` under pull_request; in b.yml", stop)

    def skip_warnings(self, files, cfg=None):
        """`night-flow check`'s lines about workflows that skip ticket PRs, on `files`: the exit
        code and its WARNING lines."""
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files):
            code, lines, _ = self.machine(cfg=cfg)
        return code, [x for x in lines if x.startswith("WARNING: ") and "ticket PRs" in x]

    def test_a_workflow_that_skips_ticket_prs_warns_when_another_runs_on_them(self):
        # #498: ticket PRs would merge on lint alone, and the night PR holds every failure
        files = [
            ("lint.yml", "on: pull_request\n"),
            ("test.yml", "on:\n  pull_request:\n    branches: [master]\n"),
            ("deploy.yml", "on:\n  push:\n    branches: [master]\n"),
        ]
        code, (line,) = self.skip_warnings(files)
        self.assertEqual(code, 0)
        self.assertEqual(
            line,
            "WARNING: test.yml skips ticket PRs, so they merge without it: "
            "add 'night/**' to `branches:` under pull_request",
        )

    def test_each_workflow_that_skips_ticket_prs_warns_on_its_own_line(self):
        # #498
        ignore = "on:\n  pull_request:\n    branches-ignore: ['night/**']\n"
        files = [
            ("ci.yml", "on:\n  push:\n    branches: ['ticket/**']\n"),
            ("a.yml", "on:\n  pull_request:\n    branches: [main]\n"),
            ("b.yml", ignore),
        ]
        _, (a, b) = self.skip_warnings(files)
        self.assertIn("a.yml skips ticket PRs, so they merge without it: add 'night/**'", a)
        self.assertIn("b.yml skips ticket PRs, so they merge without it: remove 'night/**'", b)

    def test_when_every_workflow_runs_on_ticket_prs_nothing_warns(self):
        # #498
        both = "on:\n  pull_request:\n    branches: [main]\n  push:\n    branches: ['ticket/**']\n"
        files = [
            ("lint.yml", "on: pull_request\n"),
            ("test.yml", "on:\n  pull_request:\n    branches: ['night/**', main]\n"),
            ("e2e.yml", both),  # its pull_request filter skips them, but every ticket push runs it
        ]
        self.assertEqual(self.skip_warnings(files), (0, []))

    def test_a_workflow_that_runs_on_neither_opened_nor_synchronize_gives_no_warning(self):
        # #498: a job for closed or labeled PRs checks no ticket's code
        files = [("lint.yml", "on: pull_request\n")]
        for types in ("[closed]", "\n      - labeled\n      - closed"):
            text = f"on:\n  pull_request:\n    branches: [main]\n    types: {types}\n"
            self.assertEqual(self.skip_warnings([*files, ("tidy.yml", text)]), (0, []), types)
        text = "on:\n  pull_request:\n    branches: [main]\n    types: [opened, closed]\n"
        _, (line,) = self.skip_warnings([*files, ("test.yml", text)])
        self.assertIn("test.yml skips ticket PRs", line)

    def test_with_no_workflow_on_ticket_prs_only_the_stop_names_the_edit(self):
        # #498: the STOP (#291) stays the one line
        main_only = [("test.yml", "on:\n  pull_request:\n    branches: [main]\n")]
        self.assertIn("in test.yml, add 'night/**'", self.ci_stop(main_only))
        self.assertEqual(self.skip_warnings(main_only)[1], [])

    def test_with_no_workflow_on_ticket_prs_but_required_checks_each_one_warns(self):
        # #498: requiredChecks lifts the no-CI stop, so the warning is all the owner sees
        main_only = [("test.yml", "on:\n  pull_request:\n    branches: [main]\n")]
        code, (line,) = self.skip_warnings(main_only, cfg={"requiredChecks": ["ci/circleci"]})
        self.assertEqual(code, 0)
        self.assertIn("test.yml skips ticket PRs, so they merge without it: add 'night/**'", line)

    def test_a_workflow_file_git_cant_show_falls_back_to_the_api_s_count(self):
        # #498: the unreadable file may be the real CI, so the readable ones decide nothing
        def show(*cmd):
            if cmd[1] == "ls-tree":
                return ".github/workflows/ci.yml\n.github/workflows/old.yml\n"
            if cmd[-1].endswith("ci.yml"):
                raise RuntimeError("git show failed")
            return "on:\n  pull_request:\n    branches: [main]\n"

        real = nf.preflight.workflow_texts
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, _: real(ref, show)):
            code, lines, _ = self.machine()
        self.assertEqual(code, 0)
        self.assertIn("CI: 1 GitHub Actions workflow", lines)
        self.assertFalse([x for x in lines if "old.yml" in x or "no CI" in x], lines)

    def paths_warnings(self, files):
        """`night-flow check`'s WARNING lines about `paths` filters, on the workflow `files`."""
        with mock.patch.object(nf.preflight, "workflow_texts", lambda ref, show: files):
            code, lines, _ = self.machine()
        self.assertEqual(code, 0)
        return [x for x in lines if x.startswith("WARNING: ") and "paths" in x]

    def test_a_ci_workflow_with_a_paths_filter_warns_and_names_its_file(self):
        # #293: a ticket outside its paths gets no check, and stops after its agents ran
        (line,) = self.paths_warnings([("ci.yml", "on:\n  pull_request:\n    paths: ['src/**']\n")])
        self.assertIn("ci.yml", line)
        self.assertIn("`paths:`", line)
        self.assertIn("gets no check and stops", line)

    def test_a_ci_workflow_with_a_paths_ignore_filter_warns_too(self):
        # #293: here it counts by its push to ticket branches
        push = "on:\n  push:\n    branches: ['ticket/**']\n    paths-ignore:\n      - docs/**\n"
        (line,) = self.paths_warnings([("tests.yaml", push)])
        self.assertIn("tests.yaml", line)
        self.assertIn("`paths-ignore:`", line)

    def test_a_paths_filter_that_cant_skip_a_ticket_gives_no_warning(self):
        # #293
        cases = {
            "no filter": "on:\n  pull_request:\n    branches: ['night/**']\n",
            "on a trigger that doesn't cover the night": (
                "on:\n  pull_request:\n    branches: ['night/**']\n"
                "  push:\n    branches: [main]\n    paths: ['src/**']\n"
            ),
            "with another covering trigger that has none": (
                "on:\n  pull_request:\n    paths: ['src/**']\n"
                "  push:\n    branches: ['ticket/**']\n"
            ),
        }
        for case, text in cases.items():
            self.assertEqual(self.paths_warnings([("ci.yml", text)]), [], case)

    def outside_warnings(self, cfg=None, required=("ci/circleci", "test")):
        """`night-flow check`'s WARNING lines about required checks outside GitHub Actions, when
        master requires `required`: ci/circleci is a commit status, test an Actions job."""
        rule = {
            "type": "required_status_checks",
            "parameters": {"required_status_checks": [{"context": c} for c in required]},
        }
        answers = {
            "api repos/o/app/rules/branches/master": [rule] if required else [],
            "api repos/o/app/commits/master/check-runs": {
                "check_runs": [{"name": "test", "app": {"slug": "github-actions"}}]
            },
            "api repos/o/app/commits/master/status": {"statuses": [{"context": "ci/circleci"}]},
        }
        code, lines, _ = self.machine(answers=answers, cfg=cfg)
        self.assertEqual(code, 0)
        return [x for x in lines if x.startswith("WARNING: ") and "requiredChecks" in x]

    def test_a_required_check_outside_github_actions_warns_with_the_command(self):
        # #298: night PRs would merge on the Actions check alone
        (line,) = self.outside_warnings()
        self.assertIn('"ci/circleci"', line)
        self.assertIn("master", line)
        # only the checks Actions doesn't run: the list adds to the Actions checks (#382)
        self.assertIn("""night-flow config set requiredChecks '["ci/circleci"]'`""", line)

    def test_the_command_keeps_the_names_already_set(self):
        # #298: a name the owner set stays, first
        cfg = {"requiredChecks": ["lint"]}
        (line,) = self.outside_warnings(cfg=cfg)
        want = """requiredChecks '["lint", "ci/circleci"]'`"""
        self.assertIn(want, line)

    def test_a_required_check_already_in_required_checks_gives_no_warning(self):
        # #298
        self.assertEqual(self.outside_warnings(cfg={"requiredChecks": ["ci/circleci"]}), [])

    def test_no_required_checks_on_the_default_branch_gives_no_warning(self):
        # #298
        self.assertEqual(self.outside_warnings(required=()), [])

    def test_a_check_branch_protection_requires_counts_and_an_unreadable_one_is_quiet(self):
        # #298: classic protection too; a warning never comes from a GitHub error
        statuses = {"api repos/o/app/commits/master/status": {"statuses": [{"context": "ci/jk"}]}}
        protection = "api repos/o/app/branches/master/protection/required_status_checks"
        _, lines, _ = self.machine(answers={**statuses, protection: {"contexts": ["ci/jk"]}})
        self.assertEqual(
            [x for x in lines if '"ci/jk"' in x and "requiredChecks" in x],
            [
                'WARNING: master requires the check "ci/jk", which GitHub Actions doesn\'t run, so '
                "a night PR would merge without waiting for it: add it with "
                "`night-flow config set requiredChecks '[\"ci/jk\"]'`"
            ],
        )
        broken = {**statuses, protection: RuntimeError("HTTP 502")}
        code, lines, _ = self.machine(answers=broken)
        self.assertEqual(code, 0)
        self.assertEqual([x for x in lines if "requiredChecks" in x], [])

    def test_each_machine_problem_says_what_to_do(self):
        _, lines, _ = self.machine(installed=False)
        self.assertIn(
            "WARNING: the short command `night-flow` isn't installed: run `night-flow setup`",
            lines,
        )
        self.assertFalse(any(x.startswith("short command: ") for x in lines))
        _, lines, _ = self.machine(on_path=False)
        (line,) = [x for x in lines if "PATH" in x]
        self.assertTrue(line.startswith("WARNING: ~/.local/bin isn't on your terminal's PATH"))
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', line)
        self.assertIn("~/.local/bin/night-flow start", line)
        _, lines, _ = self.machine(workflows=DYNAMIC)
        self.assertFalse(any(x.startswith("CI: ") for x in lines))
        self.assertTrue(any(x.startswith("STOP: no CI in this repo") for x in lines))
        _, lines, _ = self.machine(env={"ANTHROPIC_API_KEY": "k"})
        self.assertFalse(any(x.startswith("token: ") for x in lines))
        self.assertTrue(any("ANTHROPIC_API_KEY is set" in x for x in lines))

    def test_gh_signed_out_stops_before_any_github_call(self):
        code, lines, calls = self.machine(gh_auth=False)
        self.assertEqual(code, 1)
        self.assertIn("STOP: gh isn't signed in to GitHub: run `gh auth login`", lines)
        self.assertNotIn("gh: signed in", lines)
        self.assertEqual([c for c in calls if "rulesets" in c or "label" in c], [])

    def test_check_creates_the_nights_labels_so_prep_can_add_them(self):
        # #206: the preflight creates the night's label; prep no longer does
        _, _, calls = self.machine()
        made = [c for c in calls if c.startswith("label create")]
        self.assertEqual(len(made), 2, calls)
        self.assertTrue(any(nf.STOP_LABEL in c for c in made))
        self.assertTrue(any("night-flow:tonight" in c for c in made))

    def test_a_mac_laptop_warns_about_the_lid(self):
        def pmset(out):
            return lambda *cmd: out if cmd[0] == "pmset" else signed_in(*cmd)

        laptop = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged"
        self.assertIn("keep the lid open", nf.laptop_problem("darwin", pmset(laptop)))
        self.assertIsNone(nf.laptop_problem("darwin", pmset("Now drawing from 'AC Power'")))
        self.assertIsNone(nf.laptop_problem("linux", pmset(laptop)))
        self.assertIsNone(nf.laptop_problem("darwin", signed_in))  # pmset failed: no guess
        lines = nf.warning_lines(pmset(laptop), "darwin", lambda c: "/x")
        self.assertTrue(any("keep the lid open" in line for line in lines))

    def test_no_keep_awake_warns(self):
        self.assertIn("nothing keeps", nf.awake_problem("linux", lambda name: None))
        self.assertIsNone(nf.awake_problem("darwin", lambda name: "/usr/bin/caffeinate"))
        self.assertIn("caffeinate", nf.awake_problem("darwin", lambda name: None))


def origin_at(url):
    """`run` where claude is signed in and origin is at `url` (None: no origin remote)."""

    def run(*cmd, cwd=None, env=None):
        if cmd == ("git", "remote", "get-url", "origin"):
            if url is None:
                raise RuntimeError("git remote get-url origin failed: error: No such remote")
            return url
        return signed_in(*cmd, cwd=cwd, env=env)

    return run


class Origin(unittest.TestCase):
    """#473: branches go to origin and PRs to gh's default repo: the two must be one repo."""

    def stops(self, url, moved=None):
        """origin_stops for an origin at `url`, GitHub answering `moved` ({written: its
        nameWithOwner now}) for a repo renamed or transferred, every other repo as written."""
        moved = moved or {}

        def view(args):
            return {"nameWithOwner": moved.get(args[2], args[2])}

        return nf.origin_stops("o/app", Path("."), origin_at(url), FakeGitHub({"repo view": view}))

    def test_origin_of_gh_s_repo_by_https_ssh_or_another_case_has_no_stop(self):
        for url in (
            ORIGIN,
            "https://github.com/o/app",
            "git@github.com:o/app.git",
            "ssh://git@github.com/O/App.git",
            "https://token@github.com/o/app.git/",
        ):
            self.assertEqual(self.stops(url), [], url)

    def test_an_origin_written_with_the_repo_s_old_name_has_no_stop(self):
        # gh's repo is GitHub's name now; a renamed or transferred repo's old URL redirects
        self.assertEqual(self.stops("https://github.com/o/old-app.git", {"o/old-app": "o/app"}), [])

    def test_origin_of_another_repo_stops_with_the_commands_that_fix_it(self):
        (line,) = self.stops("git@github.com:me/app.git")
        self.assertIn("origin is me/app", line)
        self.assertIn("`gh repo set-default me/app`", line)
        self.assertIn("`git remote set-url origin https://github.com/o/app.git`", line)

    def test_no_origin_remote_stops(self):
        (line,) = self.stops(None)
        self.assertIn("no `origin` remote", line)
        self.assertIn("git remote add origin https://github.com/o/app.git", line)

    def test_an_origin_that_names_no_github_repo_has_no_stop(self):
        self.assertEqual(self.stops("/srv/git/app.git"), [])  # nothing to compare: no stop

    def test_an_origin_github_cant_find_is_compared_as_written(self):
        github = FakeGitHub({"repo view": RuntimeError("gh repo view failed: HTTP 404")})
        (line,) = nf.origin_stops(
            "o/app", Path("."), origin_at("git@github.com:me/app.git"), github
        )
        self.assertIn("origin is me/app", line)


class NightBranch(unittest.TestCase):
    """#120: a merged ticket's issue closes, but its code is on the default branch only once
    the night branch is: the start, the report and the end box say when it isn't yet."""

    def setUp(self):
        # 12-03: squash-merged by its PR; 12-04: nothing merged into it; 12-05: never merged
        same = ("main", "night/2026-12-04", "night/2026-12-06")
        _, self.origin, self.top = cloned(self, {"app.js": "x = 1\n"}, push=same, name="app")
        for night in ("night/2026-12-03", "night/2026-12-05"):
            git("switch", "-qc", night, "main", cwd=self.top)
            commit(self.top, {f"{night[-2:]}.js": "y\n"}, f"ticket of {night}")
            git("push", "-q", "origin", f"HEAD:refs/heads/{night}", cwd=self.top)
        git("fetch", "-q", "origin", cwd=self.top)
        self.prs = [
            {"headRefName": "night/2026-12-03", "state": "MERGED", "url": "https://pr/3"},
            {"headRefName": "night/2026-12-05", "state": "CLOSED", "url": "https://pr/4"},
            {"headRefName": "feature", "state": "OPEN", "url": "https://pr/9"},
        ]

    def test_an_unmerged_earlier_night_branch_gives_one_warning_line_at_start(self):
        real = nf.process.run
        n = PreFlight.night(self, {"pr list": self.prs})

        def real_git(*cmd, **k):
            origin = cmd[:2] == ("git", "remote")  # its folder is no checkout: o/app's origin
            return real(*cmd, **k) if cmd[0] == "git" and not origin else signed_in(*cmd, **k)

        with mock.patch.object(nf.process, "run", real_git):
            n.opener.preflight()
        self.assertEqual(
            n.warned,
            [
                "WARNING: night/2026-12-05 isn't on main yet: no PR yet; "
                "/night-flow:morning opens one"
            ],
        )

    def test_an_open_pr_is_named(self):
        prs = [
            *self.prs,
            {"headRefName": "night/2026-12-05", "state": "OPEN", "url": "https://pr/5"},
        ]
        lines = nf.unmerged_nights(
            "main", "night/2026-12-06", FakeGitHub({"pr list": prs}), nf.process.run
        )
        self.assertEqual(lines, ["night/2026-12-05 isn't on main yet: merge its PR https://pr/5"])

    def test_the_report_and_the_end_box_say_whether_the_night_branch_is_merged(self):
        state = night_state({"1": {"title": "a", "status": "merged"}})
        tickets = self.branch_state(state, FakeGitHub({"pr list": self.prs}))
        report = nf.render_report(state)
        line = "night/2026-12-05 isn't on main yet: no PR yet; /night-flow:morning opens one"
        self.assertIn(line, report.splitlines())
        b = fake_board()
        night = nf.night_lines(None, tickets.night["nightBranch"])
        box = nf.summary_box(b, "/r.md", nf.Style(), 200, night)
        self.assertTrue(any(line in row for row in box), box)
        merged = {
            "branch": "night/2026-12-03",
            "default": "main",
            "merged": True,
            "pr": "https://pr/3",
        }
        self.assertEqual(nf.branch_line(merged), "night/2026-12-03 is on main (https://pr/3)")

    def test_a_night_with_nothing_merged_says_nothing_about_its_branch(self):
        state = night_state({"1": {"title": "a", "status": "stopped", "reason": "x"}})
        github = FakeGitHub({})
        self.branch_state(state, github)
        self.assertNotIn("isn't on", nf.render_report(state))
        self.assertEqual(github.calls, [])

    def branch_state(self, state, github):
        """The end report's record of the 2026-12-05 night's branch, in the night folder
        `state`; return its ticket records."""
        folder = nf.NightFolder(state)
        tickets = nf.Tickets.read(folder.results)
        end = nf.EndReport(None, None, github, folder, night_of(date="2026-12-05"), None)
        end.branch_state(tickets)
        return tickets

    def test_morning_says_so_and_has_a_step_for_a_conflicting_pr(self):
        morning = (PLUGIN / "skills" / "morning" / "SKILL.md").read_text()
        self.assertIn("isn't on", morning)
        self.assertIn("conflict", morning)

    def test_morning_marks_the_night_s_draft_pr_ready_instead_of_opening_one(self):
        # #440: the night opened the PR as a draft; the morning marks it ready, never merges
        morning = (PLUGIN / "skills" / "morning" / "SKILL.md").read_text()
        self.assertIn("`gh pr ready <url>`", morning)
        self.assertNotIn("offer to open the PR", morning)
        self.assertIn("Never merge it", morning)


if __name__ == "__main__":
    unittest.main()
