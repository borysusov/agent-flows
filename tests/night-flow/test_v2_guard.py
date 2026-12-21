"""The new code's hook (hooks/fence.py), through its real interface: JSON on stdin, exit 2
blocks. For a new code agent it blocks only what the environment can't: `git stash` but
list and show, and `git reset --hard` in a night worktree. The old hook leaves those agents
alone; the environment fences their pushes and merges."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_outside import night_v2
from fakes import PLUGIN, load

fence = load("fence", PLUGIN / "hooks" / "fence.py")


def hook(name, command, cwd, agent=True):
    """Run the hook `name` (a file in hooks/) on a Bash `command` in `cwd`; return the
    process."""
    env = {k: v for k, v in os.environ.items() if k not in (fence.MARK, "NIGHT_FLOW_RUN")}
    if agent:
        env[fence.MARK] = "1"
    data = {"tool_input": {"command": command}, "cwd": str(cwd)}
    return subprocess.run(
        [sys.executable, str(PLUGIN / "hooks" / name)],
        input=json.dumps(data),
        capture_output=True,
        text=True,
        env=env,
        cwd=tempfile.mkdtemp(),
        check=False,
    )


def worktree():
    """A ticket's worktree as the new code lays it out: <home>/.night-flow/<repo>/v2-<id>/wt/3."""
    wt = Path(tempfile.mkdtemp()) / ".night-flow" / "o-app" / "v2-2026-12-21" / "wt" / "3"
    wt.mkdir(parents=True)
    return wt


BLOCKED = (
    "git stash",
    "git stash push -m wip",
    "git -C . stash pop",
    'bash -c "git stash drop"',
    "npm test && git stash apply",
    "git reset --hard",
    "git reset -q --hard HEAD~1",
)
ALLOWED = (
    "git stash list",
    "git stash show -p",
    "git reset --soft HEAD~1",
    "git status",
    "git commit -m 'stash the reset --hard idea'",
    "git push origin HEAD",  # the environment fences it
    "gh pr merge 5",
)


class TheNewHook(unittest.TestCase):
    def test_an_agent_is_blocked_from_what_the_environment_cant_fence(self):
        wt = worktree()
        for command in BLOCKED:
            p = hook("fence.py", command, wt)
            self.assertEqual(p.returncode, 2, command)
            self.assertIn("night-flow fence", p.stderr)

    def test_everything_else_is_left_to_the_environment(self):
        wt = worktree()
        for command in ALLOWED:
            self.assertEqual(hook("fence.py", command, wt).returncode, 0, command)

    def test_a_reset_hard_outside_the_nights_worktrees_is_allowed(self):
        tmp = worktree().parents[1] / "tmp" / "3" / "base"
        tmp.mkdir(parents=True)
        self.assertEqual(hook("fence.py", "git reset --hard", tmp).returncode, 0)
        self.assertEqual(hook("fence.py", "git stash", tmp).returncode, 2)

    def test_any_other_session_is_left_alone(self):
        for command in BLOCKED:
            p = hook("fence.py", command, tempfile.mkdtemp(), agent=False)
            self.assertEqual(p.returncode, 0, command)

    def test_inside_a_night_worktree_it_holds_without_the_mark(self):
        self.assertEqual(hook("fence.py", "git stash", worktree(), agent=False).returncode, 2)

    def test_the_night_marks_its_agents(self):
        night = night_v2(self)
        self.assertEqual({a.env.get(fence.MARK) for a in night.fake.asked}, {"1"})


class TheOldHook(unittest.TestCase):
    def test_it_leaves_a_new_code_agent_to_the_new_hook(self):
        for command in ("git push origin HEAD", "gh pr merge 5", "git merge origin/main"):
            p = hook("guard.py", command, worktree())
            self.assertEqual(p.returncode, 0, command)
            p = hook("guard.py", command, worktree(), agent=False)
            self.assertEqual(p.returncode, 0, command)

    def test_the_hooks_file_runs_both(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
        commands = [h["command"] for m in hooks["hooks"]["PreToolUse"] for h in m["hooks"]]
        self.assertTrue(any("hooks/fence.py" in c for c in commands))
        self.assertTrue(any("hooks/guard.py" in c for c in commands))


if __name__ == "__main__":
    unittest.main()
