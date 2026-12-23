"""`bench/smoke.py check` on the events night-flow itself writes: a whole night
through the smoke's paths, on night-flow's own fake GitHub (tests/night-flow), real git and fake
agents. No network. Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tests" / "night-flow")]
import setup  # noqa: E402
import smoke  # noqa: E402
from fake_night import world_of  # noqa: E402
from fake_outside import FakeOutside  # noqa: E402
from fake_team import FakeTeam  # noqa: E402
from nf import night, outside  # noqa: E402
from test_v2_landing import NIGHT, lands_on_night  # noqa: E402

ASKS = {"status": "question", "message": "reject the duplicate or merge it?"}


class Team(FakeTeam):
    """Agents that do their job, but ticket 4's, which ask; `fixed()` is called after a CI fix."""

    def __call__(self, asked):
        if asked.ticket == 4:
            return ASKS
        answer = super().__call__(asked)
        if asked.kind == "ci-fix":
            self.fixed()
        return answer


class Rehearsal(unittest.TestCase):
    def setUp(self):
        _, self.top, self.world = world_of(self, (2, 3, 4, 6))
        self.world.issues[6]["blockedBy"] = [2]
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        team = Team()
        self.fake = FakeOutside(self.world, team)
        self.world.red["test"] = 2  # ticket 2's first run and its re-run
        self.world.blocked = ("ticket/3",)
        theirs = {"src/t2.js": "export const t2 = () => 'theirs'\n"}
        move = lambda: lands_on_night(self.top, theirs, smoke.MOVED)  # noqa: E731
        team.fixed = lambda: self.world.when("pr view", move)

    def start(self, run, resume=False):
        gate = outside.Outside(run, now=self.fake.clock.now, sleep=self.fake.clock.sleep)
        where = ("2026-12-21", self.home)
        return night.start(gate, self.top, where, lambda line: None, resume=resume)

    def cut_in_ci(self, cmd, **how):
        """The fake world, until the night looks at ticket 3's CI: then Ctrl+C."""
        if cmd[:3] == ["gh", "pr", "view"]:
            pr = next(p for p in self.world.prs.values() if self.world.url(p["number"]) == cmd[3])
            if pr["head"] == "ticket/3":
                raise KeyboardInterrupt
        return self.fake(cmd, **how)

    def github(self, *cmd, **_):
        """setup.run for the check's reads, from the fake GitHub."""
        if cmd[:2] == ("gh", "api") and "/actions/runs?branch=ticket/2&" in cmd[2]:
            runs = [r for r in self.world.runs.values() if r["pr"]["head"] == "ticket/2"]
            shown = [
                {"run_attempt": r["attempt"], "conclusion": r["conclusion"].lower()} for r in runs
            ]
            return json.dumps({"workflow_runs": shown})
        if cmd[:2] == ("gh", "api") and f"/commits?sha={NIGHT}&" in cmd[2]:
            log = self.world.origin.git("log", "--format=%H %s", NIGHT).stdout.splitlines()
            commits = [x.split(" ", 1) for x in log]
            return json.dumps([{"sha": s, "commit": {"message": m}} for s, m in commits])
        if cmd[-1] == "mergeCommit":  # which the fake GitHub doesn't show: found by its title
            pr = next(p for p in self.world.prs.values() if self.world.url(p["number"]) == cmd[3])
            title = pr["merged"][1][-1]["messageHeadline"]
            log = self.world.origin.git("log", "--format=%H %s", NIGHT).stdout.splitlines()
            oid = next(x.split(" ")[0] for x in log if x.endswith(f" {title}"))
            return json.dumps({"mergeCommit": {"oid": oid}})
        if cmd[:2] == ("gh", "api") and "/commits?sha=" in cmd[2]:
            head = cmd[2].partition("?sha=")[2].partition("&")[0]
            log = self.world.origin.git("log", "--format=%H", head).stdout.split()
            return json.dumps([{"sha": s} for s in log])
        r = self.world.run(cmd[1:])
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_the_check_reads_what_a_night_writes(self):
        self.assertEqual(self.start(self.cut_in_ci), night.INTERRUPTED)
        self.start(self.fake, resume=True)
        out = io.StringIO()
        with (
            mock.patch.object(setup, "STATE", self.home / ".night-flow"),
            mock.patch.object(setup, "run", self.github),
            contextlib.redirect_stdout(out),
            self.assertRaises(SystemExit),
        ):
            smoke.main(["check", self.world.repo])
        said = [x for x in out.getvalue().splitlines() if x.startswith(("ran", "NOT RUN"))]
        self.assertEqual([x[:3] for x in said], ["ran"] * 5 + ["NOT"], out.getvalue())
        self.assertIn("no second night ran", said[-1])


if __name__ == "__main__":
    unittest.main()
