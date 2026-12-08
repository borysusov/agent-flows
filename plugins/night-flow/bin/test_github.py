"""The GitHub seam: the in-memory adapter tests use, and the repo facts read through either one."""

import ast
import datetime
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeGitHub, in_turn, nf


class InMemoryGitHub(unittest.TestCase):
    def test_a_call_gets_the_answer_of_the_longest_key_its_args_start_with(self):
        github = FakeGitHub({"pr view": {"state": "OPEN"}, "pr view 7": {"state": "MERGED"}})
        self.assertEqual(github.json("pr", "view", "7", "--json", "state"), {"state": "MERGED"})
        self.assertEqual(github.json("pr", "view", "8", "--json", "state"), {"state": "OPEN"})

    def test_gh_returns_the_answer_as_text_and_json_parses_it(self):
        github = FakeGitHub({"api user": "me", "repo view": {"nameWithOwner": "o/app"}})
        self.assertEqual(github.gh("api", "user", "--jq", ".login"), "me")
        self.assertEqual(github.gh("repo", "view"), '{"nameWithOwner": "o/app"}')
        self.assertEqual(github.json("repo", "view"), {"nameWithOwner": "o/app"})

    def test_a_call_no_key_matches_gets_the_default(self):
        self.assertEqual(FakeGitHub({}).gh("issue", "edit", "1"), "")
        self.assertIsNone(FakeGitHub({}).json("issue", "list", "--limit", "5"))
        self.assertEqual(FakeGitHub({}, default=[]).json("issue", "list", "--limit", "5"), [])

    def test_an_error_answer_is_raised_and_quiet_swallows_it(self):
        github = FakeGitHub({"pr merge": RuntimeError("HTTP 405")})
        with self.assertRaises(RuntimeError):
            github.gh("pr", "merge", "7", "--rebase")
        self.assertEqual(github.quiet("pr", "merge", "7", "--rebase"), "")

    def test_a_function_answers_from_the_args(self):
        github = FakeGitHub({"issue view": lambda args: {"number": int(args[2])}})
        self.assertEqual(github.json("issue", "view", "4", "--json", "number"), {"number": 4})

    def test_in_turn_answers_each_call_with_the_next_then_keeps_the_last(self):
        github = FakeGitHub({"pr view": in_turn({"state": "OPEN"}, {"state": "MERGED"})})
        states = [github.json("pr", "view", "7")["state"] for _ in range(3)]
        self.assertEqual(states, ["OPEN", "MERGED", "MERGED"])

    def test_sent_lists_the_calls_that_start_with_a_prefix(self):
        github = FakeGitHub({})
        github.gh("issue", "comment", "1", "--body", "hi", retry=False)
        github.quiet("issue", "edit", "1", "--add-label", "x")
        github.json("pr", "view", "1")
        self.assertEqual(github.sent("issue comment"), [("issue", "comment", "1", "--body", "hi")])
        self.assertEqual(len(github.calls), 3)

    def test_once_lists_the_calls_sent_without_retry(self):
        github = FakeGitHub({})
        github.gh("pr", "merge", "7", "--rebase", retry=False)
        github.quiet("issue", "comment", "7", "--body", "hi", retry=False)
        github.gh("pr", "view", "7")
        self.assertEqual(
            github.once,
            [("pr", "merge", "7", "--rebase"), ("issue", "comment", "7", "--body", "hi")],
        )


class ProtectionChecks(unittest.TestCase):
    """#106: classic branch protection's required checks count too."""

    PATH = "api repos/o/r/branches/night/2026-12-06/protection/required_status_checks"

    def test_required_checks_from_classic_protection(self):
        body = {"contexts": ["lint"], "checks": [{"context": "e2e", "app_id": 1}]}
        github = FakeGitHub({self.PATH: body})
        self.assertEqual(nf.protection_checks("o/r", "night/2026-12-06", github), ["e2e", "lint"])
        self.assertEqual(github.calls, [tuple(self.PATH.split())])

    def test_no_protection_or_no_rights_is_none(self):
        for err in ("gh: Branch not protected (HTTP 404)", "gh: Not Found (HTTP 404)", "HTTP 403"):
            github = FakeGitHub({self.PATH: RuntimeError(err)})
            self.assertEqual(nf.protection_checks("o/r", "night/2026-12-06", github), [], err)

    def test_any_other_error_is_raised(self):
        github = FakeGitHub({self.PATH: RuntimeError("HTTP 500")})
        with self.assertRaises(RuntimeError):
            nf.protection_checks("o/r", "night/2026-12-06", github)


class MergeMethods(unittest.TestCase):
    def test_merge_methods_from_the_repo(self):
        self.assertEqual(nf.merge_methods({}), ["rebase", "squash", "merge"])
        self.assertEqual(
            nf.merge_methods({"rebaseMergeAllowed": False, "squashMergeAllowed": False}),
            ["merge"],
        )


class RateLimitWait(unittest.TestCase):
    """How long a rate limit is waited out, from GitHub's `rate_limit` answer."""

    NOW = datetime.datetime(2026, 12, 7, 4, 0)

    def wait(self, err, rate_limit):
        github = FakeGitHub({"api rate_limit": rate_limit})
        with mock.patch.object(nf.process, "now", lambda: self.NOW):
            return nf.limit_wait(err, github)

    def spent(self, minutes):
        return {
            "remaining": 0,
            "reset": int((self.NOW + datetime.timedelta(minutes=minutes)).timestamp()),
        }

    def test_a_spent_limit_waits_until_it_resets_and_five_seconds_more(self):
        limits = {"resources": {"core": self.spent(10), "graphql": {"remaining": 9, "reset": 0}}}
        self.assertEqual(self.wait("API rate limit exceeded", limits), 605)

    def test_a_graphql_error_waits_for_the_graphql_limit(self):
        limits = {"resources": {"core": self.spent(30), "graphql": self.spent(2)}}
        self.assertEqual(self.wait("GraphQL: API rate limit already exceeded", limits), 125)

    def test_a_secondary_limit_has_no_reset_and_waits_a_minute(self):
        limits = {"resources": {"core": {"remaining": 9, "reset": 0}}}
        self.assertEqual(self.wait("secondary rate limit", limits), nf.SECONDARY_WAIT)

    def test_an_unreadable_rate_limit_waits_a_minute(self):
        self.assertEqual(self.wait("rate limit", RuntimeError("HTTP 502")), nf.SECONDARY_WAIT)
        self.assertEqual(self.wait("rate limit", "not json"), nf.SECONDARY_WAIT)


class OneSeam(unittest.TestCase):
    """GitHub in github.py is the only code that runs gh, so tests can fake every call."""

    def test_no_code_outside_github_py_runs_gh(self):
        found = []
        for path in sorted(Path(nf.__file__).parent.rglob("*.py")):
            if path.name != "github.py":
                found += [f"{path.name}:{line}" for line in gh_runs(path.read_text())]
        self.assertEqual(found, [], "run gh through GitHub (github.py), not directly")

    def test_the_check_finds_gh_run_directly(self):
        source = "run('gh', 'auth')\nsubprocess.run(['gh', 'pr'])\nPopen(('gh', 'api'))\n"
        self.assertEqual(gh_runs(source), [1, 2, 3])
        self.assertEqual(gh_runs("if cmd[0] == 'gh':\n    say('gh is old')\n"), [])


def gh_runs(source):
    """The lines of `source` with a call whose command is gh: its first argument is "gh", or a
    list or tuple starting with "gh"."""

    def is_gh(arg):
        if isinstance(arg, (ast.List, ast.Tuple)) and arg.elts:
            arg = arg.elts[0]
        return isinstance(arg, ast.Constant) and arg.value == "gh"

    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and node.args and is_gh(node.args[0])
    ]
