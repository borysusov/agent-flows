"""The two hooks, through their real interface: JSON on stdin, exit 2 blocks. For a night agent
hooks/fence.py blocks only what its environment can't: `git stash` but list and show, and `git
reset --hard` in a night worktree. In a session where the owner ran /night-flow:prep,
hooks/guard.py blocks a push to the default branch."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_outside import night_v2
from fake_repo import cloned, git
from fakes import PLUGIN, load

sys.path.insert(0, str(PLUGIN / "hooks"))  # guard.py imports fence, as python3 finds it there
fence = load("fence", PLUGIN / "hooks" / "fence.py")
guard = load("guard", PLUGIN / "hooks" / "guard.py")


def hook(name, command, cwd, agent=True, **more):
    """Run the hook `name` (a file in hooks/) on a Bash `command` in `cwd`, `more` in its JSON;
    return the process."""
    env = {k: v for k, v in os.environ.items() if k != fence.MARK}
    if agent:
        env[fence.MARK] = "1"
    data = {"tool_input": {"command": command}, "cwd": str(cwd), **more}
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
    """A ticket's worktree as a night lays it out: <home>/.night-flow/<repo>/v2-<id>/wt/3."""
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


class TheFence(unittest.TestCase):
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


PREP = "<command-name>/night-flow:prep</command-name>"
# what claude writes in the transcript as the owner runs the command
PREP_RUN = {
    "type": "user",
    "message": {"content": f"<command-message>night-flow:prep</command-message>\n{PREP}"},
}


def said(kind, *blocks):
    return {"type": kind, "message": {"content": list(blocks)}}


def transcript(*entries):
    path = Path(tempfile.mkdtemp()) / "t.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return str(path)


class PrepPush(unittest.TestCase):
    """#91: in a prep session no push reaches the default branch."""

    def test_pushes_to_the_default_branch(self):
        for command in (
            "git push origin main",
            "git push origin HEAD:main",
            "git push origin +main",
            "git push --force origin main 2>&1 | tail -5",
            "git push origin 'main'",
            "git push -u origin refs/heads/main",
            "git push",  # on main
            "git push origin HEAD",
            "git push origin --all",
            "git push --mirror",
            "git push origin :main",
            "git push origin feature main",
            "git add . && git commit -m x && git push origin feature:main",
            "git status\ngit push origin main",
            "if true; then git push origin main; fi",
            "(git push origin main)",
            "git push -o ci.skip origin main",
            "git -C . push origin main",
            "env git push origin main",
            "GIT_TRACE=1 git push origin main",
            "bash -c 'git push origin main'",
        ):
            self.assertTrue(guard.pushes_to(command, "main", "main"), command)

    def test_other_pushes(self):
        for command in (
            "git push origin night-flow-config",
            "git push -u origin HEAD",  # on a branch of its own
            "git push",
            "git push origin main:copy",
            "git push origin docs/main",
            "git push origin config > main",
            "git log main",
            "echo git push origin main",
            "git stash push main",
        ):
            self.assertFalse(guard.pushes_to(command, "main", "night-flow-config"), command)

    def test_only_the_owners_prep_command_counts(self):
        self.assertTrue(guard.in_prep(transcript(PREP_RUN)))
        text = {"type": "text", "text": PREP}
        self.assertTrue(guard.in_prep(transcript(said("user", text))))
        # a tool's output or an agent's words that quote the command: nobody ran it
        output = {"type": "tool_result", "content": PREP}
        others = (said("user", output), said("assistant", text), {"type": "user", "x": PREP})
        self.assertFalse(guard.in_prep(transcript(*others)))
        self.assertFalse(guard.in_prep(None))
        self.assertFalse(guard.in_prep("/no/such/transcript.jsonl"))

    def pushed(self, command, *entries, branch="main", default="main"):
        """The guard on `command` in a clone on `branch` whose origin's default is `default`."""
        _, _, top = cloned(self, {"a": "1\n"}, push=(default,), default=default, chdir=False)
        git("fetch", "-q", "origin", cwd=top)
        git("remote", "set-head", "origin", default, cwd=top)
        git("checkout", "-q", "-B", branch, cwd=top)
        path = transcript(*entries)
        return hook("guard.py", command, top, agent=False, transcript_path=path)

    def test_the_hook_blocks_it_only_in_prep(self):
        p = self.pushed("git push origin main", PREP_RUN)
        self.assertEqual(p.returncode, 2)
        self.assertIn("night-flow guard: Prep never pushes to the default branch (main)", p.stderr)
        self.assertEqual(self.pushed("git push", PREP_RUN).returncode, 2)  # on main
        for p in (
            self.pushed("git push origin prep-config", PREP_RUN),
            self.pushed("git push", PREP_RUN, branch="x"),
            self.pushed("git push origin main"),
        ):
            self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_the_default_branch_is_the_one_origin_has(self):
        for command, code in (("git push origin trunk", 2), ("git push origin main", 0)):
            p = self.pushed(command, PREP_RUN, branch="x", default="trunk")
            self.assertEqual(p.returncode, code, command)

    def test_where_git_cant_say_it_main_and_master_are(self):
        path = transcript(PREP_RUN)
        for command, code in (
            ("git push origin main", 2),
            ("git push origin master", 2),
            ("git push origin x", 0),
        ):
            p = hook("guard.py", command, tempfile.mkdtemp(), agent=False, transcript_path=path)
            self.assertEqual(p.returncode, code, command)


class HooksFile(unittest.TestCase):
    def test_it_runs_both_and_each_is_there(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
        commands = [h["command"] for m in hooks["hooks"]["PreToolUse"] for h in m["hooks"]]
        files = {c.split("/hooks/")[1].rstrip('"') for c in commands}
        self.assertEqual(files, {p.name for p in (PLUGIN / "hooks").glob("*.py")})


if __name__ == "__main__":
    unittest.main()
