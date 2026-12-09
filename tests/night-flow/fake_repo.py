"""A real git repo for the tests: git, commits, an identity to commit with, and the test
files the protected-lines and test-path tests share."""

import os
import subprocess
import tempfile
from pathlib import Path
from unittest import mock


def git(*args, cwd):
    return subprocess.run(
        ["git", "-c", "core.editor=true", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo, files, msg):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git("add", "-A", cwd=repo)
    git("commit", "-qm", msg, cwd=repo)


def identity(test):
    """A git author and committer for a test that commits: a CI runner has none (macOS git
    makes one up, so such a test passes there without)."""
    who = {
        f"GIT_{r}_{k}": v
        for r in ("AUTHOR", "COMMITTER")
        for k, v in (("NAME", "t"), ("EMAIL", "t@t"))
    }
    env = mock.patch.dict(os.environ, who)
    env.start()
    test.addCleanup(env.stop)


OLD_TEST = "it('caps the size', () => {\n  expect(size).toBeLessThan(500)\n})\n"


NEW_TEST = "it('sums', () => {\n  expect(sum(1, 2)).toBe(3)\n})\n"


# Go golden files, Django tests and Jest snapshots: one path per pattern #386 added
GO_DJANGO_JEST_TEST_PATHS = (
    "pkg/testdata/golden.txt",
    "tests.py",
    "app/tests.py",
    "src/__snapshots__/page.txt",
    "ui/button.test.js.snap",
    "src/snapshots/app__render.snap",
)


def cloned(test, files, push=("night/2026-12-06",), default="main", name="top", chdir=True):
    """A clone `name` of a new bare origin whose default branch is `default`, for `test` (with
    an identity to commit with): one commit "base" of `files`, pushed as each branch of `push`,
    and the clone the working folder until the test ends unless not `chdir`. Return (root,
    origin, clone): both sit in root, a new temp folder."""
    identity(test)
    root = Path(tempfile.mkdtemp())
    origin, top = root / "origin", root / name
    git("init", "-q", "--bare", "-b", default, str(origin), cwd=root)
    git("clone", "-q", str(origin), str(top), cwd=root)
    commit(top, files, "base")
    git("push", "-q", "origin", *(f"HEAD:refs/heads/{b}" for b in push), cwd=top)
    if chdir:
        test.addCleanup(os.chdir, os.getcwd())
        os.chdir(top)
    return root, origin, top
