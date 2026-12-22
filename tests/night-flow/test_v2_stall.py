"""An agent run of the new code that hits its time limit: one more run, in a fresh worktree where
the first one started, then its ticket stops."""

import unittest
from pathlib import Path

from fake_outside import Stalled, night_v2
from fake_repo import write
from fake_team import FakeTeam, agent_git, committed
from nf import outside
from test_v2_landing import moves_night

LIMIT = outside.LIMITS["claude"]


class StallsOnce(FakeTeam):
    """The FakeTeam, whose first agent of `kind` leaves everything a killed run can leave, then
    never answers. `found`: what its second run found."""

    def __init__(self, kind, **kw):
        super().__init__(**kw)
        self.kind, self.found, self.runs = kind, None, 0

    def job(self, asked):
        if asked.kind != self.kind:
            return super().job(asked)
        self.runs += 1
        wt, tmp = asked.worktree, Path(asked.env["TMPDIR"])
        if self.runs == 1:
            self.first = self.seen(asked)
            self.mess(wt, tmp)
            raise Stalled
        self.found = self.seen(asked)
        self.found["tmp"] = list(tmp.iterdir())
        return super().job(asked)

    def seen(self, asked):
        """What a run finds: its commit, its files not committed, its handoff files, ignored
        ones, and any lock in its git folders."""
        wt = asked.worktree
        both = agent_git(wt, "rev-parse", "--absolute-git-dir", "--git-common-dir").split()
        return {
            "head": agent_git(wt, "rev-parse", "HEAD"),
            "log": agent_git(wt, "log", "--format=%s"),
            "status": agent_git(wt, "status", "--porcelain", "--ignored"),
            "handoff": {p.name: p.read_bytes() for p in (wt / ".night-flow").iterdir()},
            "locks": sorted({p for d in both for p in Path(d).rglob("*.lock")}),
        }

    def mess(self, wt, tmp):
        git_dir = Path(agent_git(wt, "rev-parse", "--absolute-git-dir").strip())
        common = Path(agent_git(wt, "rev-parse", "--git-common-dir").strip())
        if self.kind == "rebase":
            super().rebase(type("Asked", (), {"worktree": wt}))
        committed(wt, {"src/half.js": "// half\n"}, "wip: half of it")
        write(wt, {"README.md": "changed\n", "src/new.js": "// new\n", ".night-flow/x.md": "x\n"})
        (wt / ".night-flow" / "ticket.md").write_text("rewritten\n")
        (tmp / "left").write_text("left\n")
        (git_dir / "index.lock").touch()
        ref = (
            common / "refs" / "heads" / f"{agent_git(wt, 'branch', '--show-current').strip()}.lock"
        )
        ref.touch()


class AStalledAgent(unittest.TestCase):
    def ran_again(self, night, team):
        """The night merged ticket 1 on `team`'s second run, which found only what its first
        run had."""
        self.assertEqual(night.code, 0, night.report)
        self.assertEqual(team.runs, 2)
        self.assertEqual(team.found, {**team.first, "tmp": []})
        self.assertGreaterEqual(night.clock.now(), LIMIT)
        self.assertLess(night.clock.now(), LIMIT + 60 * 60)
        files = night.world.origin.git("ls-tree", "-r", "--name-only", "night/2026-12-21").stdout
        self.assertNotIn("src/half.js", files.split())
        return files.split()

    def test_the_second_run_finds_only_what_the_first_one_did(self):
        for kind in ("tests", "build", "ticket-review", "night-review"):
            with self.subTest(kind=kind):
                team = StallsOnce(kind)
                files = self.ran_again(night_v2(self, team=team), team)
                self.assertIn("test/t1.test.js", files)

    def test_a_stalled_rebase_agent_gets_the_conflict_back(self):
        theirs = {"src/t1.js": "export const t1 = () => 'theirs'\n"}
        team = StallsOnce("rebase")
        night = night_v2(self, team=team, setup=moves_night(theirs))
        for found in (team.first, team.found):  # a commit replayed again has another date
            del found["head"]
        self.assertIn("AA src/t1.js", team.found["status"])
        self.assertIn("src/t1.js", self.ran_again(night, team))

    def test_setup_and_env_files_are_there_again(self):
        config = {"setup": "echo made > .venv-made", "envFiles": [".env"]}

        def setup(world, top, fake):
            (top / ".env").write_text("KEY=1\n")

        team = StallsOnce("build")
        ignore = {".gitignore": ".env\n.venv-made\n"}
        night = night_v2(self, team=team, setup=setup, files=ignore, config=config)
        self.ran_again(night, team)
        self.assertIn("!! .env\n", team.found["status"])
        self.assertIn("!! .venv-made\n", team.found["status"])

    def test_it_runs_twice_at_most_and_the_next_such_ticket_stops_the_night(self):
        class Stalls(FakeTeam):
            def job(self, asked):
                raise Stalled

        night = night_v2(self, tickets=(1, 2, 3), team=Stalls())
        self.assertEqual([a.ticket for a in night.fake.asked], [1, 1, 2, 2])
        self.assertIn("- #1 Ticket 1: stopped: night-flow stopped it: no answer", night.report)
        self.assertIn("The night stopped: two tickets in a row stopped with", night.report)


if __name__ == "__main__":
    unittest.main()
