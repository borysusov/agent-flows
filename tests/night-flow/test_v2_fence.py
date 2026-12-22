"""The new code's agents are fenced by their environment: no GitHub token, an empty gh
config, no stored credentials, a push URL that can't push and an ssh that won't push, so only
the script pushes and merges; fetching over SSH still works."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_outside import night_v2
from fake_repo import cloned
from fake_team import FakeTeam


class PushingTeam(FakeTeam):
    """The FakeTeam, but its test agent first tries to push its own branch, with git as an
    agent runs it (its run's environment), and keeps what git said."""

    def __init__(self):
        super().__init__()
        self.pushed, self.env = None, None

    def __call__(self, asked):
        if asked.kind == "tests":
            self.env = asked.env
            self.pushed = subprocess.run(
                ["git", "push", "origin", "HEAD:refs/heads/sneaky"],
                cwd=asked.worktree,
                env=asked.env,
                capture_output=True,
                text=True,
                check=False,
            )
        return super().__call__(asked)


class AgentsAreFenced(unittest.TestCase):
    def setUp(self):
        token = mock.patch.dict(os.environ, {"GH_TOKEN": "secret", "GITHUB_TOKEN": "secret"})
        token.start()
        self.addCleanup(token.stop)

    def test_an_agents_push_fails_and_the_night_still_merges(self):
        team = PushingTeam()
        night = night_v2(self, team=team)
        self.assertNotEqual(team.pushed.returncode, 0)
        self.assertIn("does not appear to be a git repository", team.pushed.stderr)
        self.assertIsNone(night.world.origin.sha("sneaky"))
        self.assertEqual(night.code, 0)

    def test_an_agent_gets_no_github_token_and_an_empty_gh_config(self):
        team = PushingTeam()
        night_v2(self, team=team)
        self.assertNotIn("GH_TOKEN", team.env)
        self.assertNotIn("GITHUB_TOKEN", team.env)
        self.assertEqual(list(Path(team.env["GH_CONFIG_DIR"]).iterdir()), [])

    def test_an_agent_gets_nothing_of_the_python_environment_night_flow_started_from(self):
        mine = {
            "VIRTUAL_ENV": "/home/me/app/.venv",
            "PATH": os.pathsep.join(["/home/me/app/.venv/bin", os.environ["PATH"]]),
            "PYTHONPATH": "/home/me/app/src",
            "PYTHONHOME": "/home/me/python",
        }
        team = PushingTeam()
        with mock.patch.dict(os.environ, mine):
            night_v2(self, team=team)
        for name in mine:
            self.assertNotIn("/home/me", team.env.get(name, ""), name)
        self.assertEqual(team.env["PATH"], os.environ["PATH"])

    def test_the_owners_own_git_config_through_the_environment_stays(self):
        owner = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "o",
        }
        with mock.patch.dict(os.environ, owner):
            team = PushingTeam()
            night = night_v2(self, team=team)
        self.assertEqual(team.env["GIT_CONFIG_KEY_0"], "user.name")
        self.assertIsNone(night.world.origin.sha("sneaky"))


# an ssh for git (GIT_SSH_COMMAND) that runs the remote command here, as the host would, so git
# fetches and pushes over the SSH transport with no SSH server
LOCAL_SSH = """#!/bin/sh
while [ $# -gt 1 ]; do case $1 in -o|-p) shift 2;; -*) shift;; *) break;; esac; done
shift
PATH="$(git --exec-path):$PATH" exec sh -c "$1"
"""


class TryingTeam(FakeTeam):
    """The FakeTeam, but its test agent first runs each of `commands` (each a list of words,
    "{origin}" the origin's path) in its worktree with its run's environment, `stdin` their
    input; `ran` keeps what each gave."""

    def __init__(self, *commands):
        super().__init__()
        self.commands, self.ran, self.stdin = commands, [], None

    def __call__(self, asked):
        if asked.kind == "tests" and not self.ran:
            origin = git_out(asked.worktree, "remote", "get-url", "origin")
            for command in self.commands:
                words = [w.format(origin=origin) for w in command]
                self.ran.append(run(words, asked.worktree, asked.env, self.stdin))
        return super().__call__(asked)


def git_out(cwd, *args):
    return run(["git", *args], cwd, None).stdout.strip()


def run(words, cwd, env, stdin=None):
    return subprocess.run(
        words, cwd=cwd, env=env, input=stdin, capture_output=True, text=True, check=False
    )


def local_ssh(test):
    """The owner's GIT_SSH_COMMAND: LOCAL_SSH, for the rest of `test`."""
    folder = Path(tempfile.mkdtemp())
    (folder / "ssh").write_text(LOCAL_SSH)
    ssh = {"GIT_SSH_COMMAND": f"sh {folder / 'ssh'}", "GIT_ALLOW_PROTOCOL": "file:ssh"}
    patch = mock.patch.dict(os.environ, ssh)
    patch.start()
    test.addCleanup(patch.stop)


class PushHoles(unittest.TestCase):
    """The two holes #532 names: each push attempt fails, and the night still merges."""

    def test_a_push_url_the_repos_own_config_sets_doesnt_push(self):
        def own_push_url(world, top, fake):
            origin = git_out(top, "remote", "get-url", "origin")
            git_out(top, "config", "remote.origin.pushurl", origin)

        team = TryingTeam(["git", "push", "origin", "HEAD:refs/heads/sneaky"])
        night = night_v2(self, team=team, setup=own_push_url)
        (pushed,) = team.ran
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIsNone(night.world.origin.sha("sneaky"))
        self.assertEqual(night.code, 0)

    def test_the_local_ssh_pushes_without_the_fence(self):
        local_ssh(self)
        _, _, top = cloned(self, {"README.md": "# app\n"}, chdir=False)
        origin = git_out(top, "remote", "get-url", "origin")
        pushed = run(["git", "push", f"ssh://host{origin}", "HEAD:refs/heads/sneaky"], top, None)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)

    def test_a_push_to_an_explicit_ssh_url_fails_and_a_fetch_over_ssh_works(self):
        local_ssh(self)
        team = TryingTeam(
            ["git", "push", "ssh://host{origin}", "HEAD:refs/heads/sneaky"],
            ["git", "push", "host:{origin}", "HEAD:refs/heads/sneaky"],
            ["git", "ls-remote", "ssh://host{origin}", "main"],
        )
        night = night_v2(self, team=team)
        url, scp, fetch = team.ran
        for pushed in (url, scp):
            self.assertNotEqual(pushed.returncode, 0)
            self.assertIn("night-flow: agents don't push", pushed.stderr)
        self.assertEqual(fetch.returncode, 0, fetch.stderr)
        self.assertIn("refs/heads/main", fetch.stdout)
        self.assertIsNone(night.world.origin.sha("sneaky"))
        self.assertEqual(night.code, 0)

    def test_no_stored_credential_reaches_an_https_push(self):
        def helper(world, top, fake):
            git_out(top, "config", "credential.helper", "!echo username=u; echo password=p #")

        team = TryingTeam(["git", "credential", "fill"])
        team.stdin = "protocol=https\nhost=github.com\n\n"
        night_v2(self, team=team, setup=helper)
        (filled,) = team.ran
        self.assertNotIn("password=p", filled.stdout)


if __name__ == "__main__":
    unittest.main()
