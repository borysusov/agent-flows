"""The GitHub seam: the in-memory adapter tests use, the rate-limit wait, and that only GitHub
runs gh."""

import ast
import datetime
import inspect
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub, in_turn
from fakes import nf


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

    def test_an_error_answer_is_raised_and_try_gh_swallows_it(self):
        github = FakeGitHub({"pr merge": RuntimeError("HTTP 405")})
        with self.assertRaises(RuntimeError):
            github.gh("pr", "merge", "7", "--rebase")
        self.assertEqual(github.try_gh("pr", "merge", "7", "--rebase"), "")

    def test_try_gh_logs_the_error_it_swallows_as_the_real_one_does(self):
        lines = []
        for github in (FakeGitHub(log=lines.append), nf.GitHub(log=lines.append)):
            with mock.patch.object(github, "gh", side_effect=RuntimeError("gh pr merge failed")):
                self.assertEqual(github.try_gh("pr", "merge", "7"), "")
        self.assertEqual(lines, ["gh pr merge failed", "gh pr merge failed"])

    def test_both_adapters_have_every_method_of_the_seam_with_its_arguments(self):
        members = [m for m in vars(nf.GitHubSeam) if not m.startswith("_")]
        self.assertEqual(
            sorted(members),
            ["down", "gh", "json", "rate_limit", "try_gh", "waited", "waits_at_most"],
        )
        for cls in (nf.GitHub, FakeGitHub):
            for name in members:
                self.assertEqual(
                    inspect.signature(getattr(cls, name)),
                    inspect.signature(getattr(nf.GitHubSeam, name)),
                    f"{cls.__name__}.{name}",
                )

    def test_a_function_answers_from_the_args(self):
        github = FakeGitHub({"issue view": lambda args: {"number": int(args[2])}})
        self.assertEqual(github.json("issue", "view", "4", "--json", "number"), {"number": 4})

    def test_in_turn_answers_each_call_with_the_next_then_keeps_the_last(self):
        github = FakeGitHub({"pr view": in_turn({"state": "OPEN"}, {"state": "MERGED"})})
        states = [github.json("pr", "view", "7")["state"] for _ in range(3)]
        self.assertEqual(states, ["OPEN", "MERGED", "MERGED"])

    def test_sent_lists_the_calls_that_start_with_a_prefix(self):
        github = FakeGitHub({})
        github.gh("issue", "comment", "1", "--body", "hi", safe_to_repeat=False)
        github.try_gh("issue", "edit", "1", "--add-label", "x")
        github.json("pr", "view", "1")
        self.assertEqual(github.sent("issue comment"), [("issue", "comment", "1", "--body", "hi")])
        self.assertEqual(len(github.calls), 3)

    def test_once_lists_the_calls_sent_without_retry(self):
        github = FakeGitHub({})
        github.gh("pr", "merge", "7", "--rebase", safe_to_repeat=False)
        github.try_gh("issue", "comment", "7", "--body", "hi", safe_to_repeat=False)
        github.gh("pr", "view", "7")
        self.assertEqual(
            github.once,
            [("pr", "merge", "7", "--rebase"), ("issue", "comment", "7", "--body", "hi")],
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

    def test_a_malformed_rate_limit_answer_waits_a_minute(self):
        for limits in (
            {"resources": ["core"]},
            {"resources": {"core": "spent"}},
            {"resources": {"core": {"remaining": 0}}},
            {"resources": {"core": {"remaining": 0, "reset": "soon"}}},
            {"resources": {"core": {"remaining": 0, "reset": 10**20}}},
        ):
            with self.subTest(limits):
                self.assertEqual(self.wait("rate limit", limits), nf.SECONDARY_WAIT)


class RateLimitRead(unittest.TestCase):
    """The real GitHub reads `gh api rate_limit` once: no retry, no rate-limit wait of its own."""

    def test_a_rate_limited_rate_limit_read_waits_a_minute_once(self):
        for err in ("API rate limit exceeded", "You have exceeded a secondary rate limit"):
            with self.subTest(err):
                wait, sent = self.wait_when_rate_limit_answers(err)
                self.assertEqual(wait, nf.SECONDARY_WAIT)
                self.assertEqual(sent, [("gh", "api", "rate_limit")])

    def wait_when_rate_limit_answers(self, err):
        """The wait for a spent limit when `gh api rate_limit` fails with `err`, and what ran."""
        sent = []

        def try_run(*cmd, **k):
            sent.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, "", err)

        with mock.patch.object(nf.process, "try_run", try_run):
            wait = nf.limit_wait("API rate limit exceeded", nf.GitHub(log=sent.append))
        return wait, sent


class OneSeam(unittest.TestCase):
    """GitHub in github.py is the only code that runs gh, so tests can fake every call."""

    def test_no_code_outside_github_py_runs_gh(self):
        found = []
        for path in sorted(Path(nf.__file__).parent.rglob("*.py")):
            if path.name != "github.py":
                found += [f"{path.name}:{line}" for line in gh_runs(path.read_text())]
        self.assertEqual(found, [], "run gh through GitHub (github.py), not directly")

    def test_the_check_finds_gh_run_directly(self):
        source = (
            "run('gh', 'auth')\n"
            "subprocess.run(['gh', 'pr'])\n"
            "Popen(('gh', 'api'))\n"
            "try_run('gh api rate_limit')\n"
            "run(*('gh', 'pr'))\n"
            "subprocess.run(args=['gh', 'pr'])\n"
            "try_run('gh')\n"
        )
        self.assertEqual(gh_runs(source), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(
            gh_runs("if cmd[0] == 'gh':\n    say('ghost')\nre.search('gh version', text)\n"), []
        )


# the calls that run a shell line: a string starting with "gh " passed to one runs gh
SHELL_CALLS = {"run", "try_run", "run_command", "Popen", "check_output", "call", "system"}


def gh_runs(source):
    """The lines of `source` with a call whose command is gh: its first argument, or its
    `args` keyword, is "gh" or a list or tuple (starred or not) starting with "gh", or a shell
    line starting with "gh " given to a SHELL_CALLS call."""

    def name(call):
        f = call.func
        return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")

    def is_gh(arg, shell):
        if isinstance(arg, ast.Starred):
            arg = arg.value
        if isinstance(arg, (ast.List, ast.Tuple)) and arg.elts:
            arg = arg.elts[0]
        if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
            return False
        return arg.value == "gh" or (shell and re.match(r"gh\s", arg.value) is not None)

    def runs_gh(call):
        command = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "args")]
        return any(is_gh(arg, name(call) in SHELL_CALLS) for arg in command)

    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and runs_gh(node)
    ]


if __name__ == "__main__":
    unittest.main()
