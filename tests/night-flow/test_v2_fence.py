"""The new code's agents are fenced by their environment: no GitHub token, an empty gh
config, and a push URL that can't push, so only the script pushes and merges."""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from fake_outside import night_v2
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


if __name__ == "__main__":
    unittest.main()
