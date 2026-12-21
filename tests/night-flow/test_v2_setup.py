"""The new code's worktree setup: the config's `setup` runs in each worktree before its agents,
and `envFiles` copies only the git-ignored files it names from the checkout."""

import os
import unittest
from unittest import mock

from fake_outside import night_v2
from fake_team import FakeTeam

ENV_FILES = {".gitignore": ".env*\n"}


class LookingTeam(FakeTeam):
    """The FakeTeam, which keeps the files each agent found in its worktree, by its kind."""

    def __init__(self):
        super().__init__()
        self.found, self.env = {}, {}

    def __call__(self, asked):
        names = [p.relative_to(asked.worktree).as_posix() for p in asked.worktree.rglob("*")]
        self.found[asked.kind] = {n for n in names if not n.startswith((".git/", ".night-flow"))}
        self.env[asked.kind] = asked.env
        return super().__call__(asked)


def checkout_env_files(world, top, fake):
    """The checkout has a git-ignored env file the config names and one it doesn't: only the
    first may reach the agents."""
    (top / ".env.test").write_text("DB=test\n")
    (top / ".env.real").write_text("DB=real\n")


class Setup(unittest.TestCase):
    def test_setup_runs_in_each_worktree_before_its_agents(self):
        team = LookingTeam()
        setup = "mkdir -p .venv && echo ok > .venv/ran"
        night = night_v2(self, team=team, config={"setup": setup})
        self.assertEqual(night.code, 0)
        self.assertIn(".venv/ran", team.found["tests"])
        self.assertIn(".venv/ran", team.found["night-review"])

    def test_a_setup_that_fails_stops_the_ticket_with_its_words_before_any_agent(self):
        night = night_v2(self, config={"setup": "echo no lockfile >&2; exit 3"})
        self.assertEqual(night.code, 1)
        self.assertEqual(night.fake.asked, [])
        self.assertIn("- #1 Ticket 1: stopped: setup failed: no lockfile", night.report)

    def test_the_venv_setup_made_comes_first_on_the_agents_path(self):
        team = LookingTeam()
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": "/owner/venv"}):
            night = night_v2(self, team=team, config={"setup": "mkdir -p .venv/bin"})
        self.assertEqual(night.code, 0)
        env = team.env["tests"]
        self.assertTrue(env["PATH"].startswith(str(night.folder / "wt" / "1" / ".venv" / "bin")))
        self.assertNotIn("VIRTUAL_ENV", env)

    def test_no_setup_runs_nothing(self):
        team = LookingTeam()
        night_v2(self, team=team)
        self.assertNotIn(".venv", team.found["tests"])


class EnvFiles(unittest.TestCase):
    def test_only_the_named_git_ignored_files_are_copied(self):
        team = LookingTeam()
        night = night_v2(
            self,
            team=team,
            files=ENV_FILES,
            setup=checkout_env_files,
            config={"envFiles": [".env.test", ".env.missing", "README.md"]},
        )
        self.assertEqual(night.code, 0)
        self.assertIn(".env.test", team.found["tests"])
        self.assertNotIn(".env.real", team.found["tests"])
        said = "\n".join(night.lines)
        self.assertIn("#1 env file not copied: file .env.missing", said)
        self.assertIn("#1 env file not copied: file README.md", said)  # git tracks it
        self.assertNotIn("#1 env file not copied: file .env.test", said)


if __name__ == "__main__":
    unittest.main()
