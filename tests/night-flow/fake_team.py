"""The night's agents for a whole fake night: each one does its job in the ticket's real
worktree as an agent would (the test writer commits a test, the build commits code, a fix
commits a fix, the reviews find nothing), so the script's own checks of their work run."""

import itertools
import subprocess
import time

from fake_repo import write

# git as an agent runs it: the owner's hooks and signing are the script's problem, not the fake's
AGENT_GIT = ("git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
COMMITS = itertools.count()  # how many the agents have made


def agent_git(wt, *args):
    return subprocess.run(
        [*AGENT_GIT, *args], cwd=wt, check=True, capture_output=True, text=True
    ).stdout


def committed(wt, files, msg):
    """Write `files` ({path: text or bytes}) in the worktree `wt` and commit them as `msg`, each
    commit at a second of its own: a ticket built again on a real night never gives the same one."""
    write(wt, files)
    agent_git(wt, "add", "-A", *files)
    date = f"{int(time.time()) + next(COMMITS)} +0000"
    agent_git(wt, "commit", "-q", "--no-verify", "--date", date, "-m", msg)


DONE = {"status": "done", "message": "ok"}


class FakeTeam:
    """A FakeOutside's team (fake_outside.py): each agent run does what its kind's agent would.
    `code`: {ticket: {path: text}} the build writes (else a file of its own); `fails`: {kind:
    answer} an agent of that kind gives instead."""

    def __init__(self, code=None, fails=None):
        self.code, self.fails = code or {}, fails or {}

    def __call__(self, asked):
        if asked.kind in self.fails:
            return self.fails[asked.kind]
        try:
            return self.job(asked)
        except subprocess.CalledProcessError as e:  # an agent says so, and stops
            return {"status": "blocked", "message": f"git failed: {e.stderr.strip()[-300:]}"}

    def job(self, asked):
        job = {
            "tests": self.tests,
            "build": self.build,
            "ci-fix": self.fix,
            "review-fix": self.fix,
            "night-fix": self.fix,
            "rebase": self.rebase,
            "ticket-review": lambda a: {**DONE, "findings": []},
            "night-review": lambda a: {**DONE, "findings": []},
        }.get(asked.kind)
        return job(asked) if job else DONE

    def tests(self, asked):
        n = asked.ticket
        test = f"it('t{n}', () => {{\n  expect(t{n}()).toBe({n})\n}})\n"
        committed(asked.worktree, {f"test/t{n}.test.js": test}, f"test: #{n}")
        return DONE

    def build(self, asked):
        n = asked.ticket
        files = self.code.get(n) or {f"src/t{n}.js": f"export const t{n} = () => {n}\n"}
        committed(asked.worktree, files, f"feat: #{n}")
        return DONE

    def fix(self, asked):
        """A line more in the ticket's fix file each run, so every fix has a commit to make."""
        name = f"src/fix-{asked.ticket}.js"
        path = asked.worktree / name
        before = path.read_text() if path.exists() else ""
        committed(asked.worktree, {name: before + "// fixed\n"}, "fix: CI")
        return {**DONE, "left": []}

    def rebase(self, asked):
        """Keep the ticket's side of each conflicted file, then go on with the rebase."""
        wt = asked.worktree
        for f in agent_git(wt, "diff", "--name-only", "--diff-filter=U").split():
            agent_git(wt, "checkout", "--theirs", "--", f)
            agent_git(wt, "add", f)
        agent_git(wt, "-c", "core.editor=true", "rebase", "--continue")
        return DONE
