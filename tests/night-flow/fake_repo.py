"""A real git repo for the tests: git, commits, an identity to commit with, and the test
files the protected-lines and test-path tests share."""

import os
import shutil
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


def write(repo, files):
    """Write `files` ({path: text, or bytes for a file that isn't text}) under `repo`."""
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            (repo / name).write_bytes(text)
        else:
            (repo / name).write_text(text)


def commit(repo, files, msg):
    write(repo, files)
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
    test.addCleanup(shutil.rmtree, root, ignore_errors=True)
    origin, top = root / "origin", root / name
    git("init", "-q", "--bare", "-b", default, str(origin), cwd=root)
    git("clone", "-q", str(origin), str(top), cwd=root)
    commit(top, files, "base")
    git("push", "-q", "origin", *(f"HEAD:refs/heads/{b}" for b in push), cwd=top)
    if chdir:
        test.addCleanup(os.chdir, os.getcwd())
        os.chdir(top)
    return root, origin, top


# files no night expects, though repos have them: Latin-1 text and a binary (#466)
LATIN_1 = "caf\u00e9;cr\u00e8me\n".encode("latin-1")
BINARY = bytes(range(256))

# a hook that fails, as an owner's hook does when it needs a terminal or a tool the night lacks
FAILING_HOOK = "#!/bin/sh\necho 'hook: this needs a terminal' >&2\nexit 1\n"
FAILING_GPG = "#!/bin/sh\necho 'gpg: signing failed: No pinentry' >&2\nexit 2\n"


def owner_diff_tools(repo):
    """The owner's diff tools in `repo`: an external diff and a textconv for *.py, each
    printing OWNER where git would print the diff (#474)."""
    tool = Path(repo).parent / f"{Path(repo).name}-owner-diff"
    tool.write_text("#!/bin/sh\necho OWNER\n")
    tool.chmod(0o755)
    git("config", "diff.external", str(tool), cwd=repo)
    git("config", "diff.owner.textconv", str(tool), cwd=repo)
    (Path(repo) / ".git" / "info").mkdir(exist_ok=True)
    (Path(repo) / ".git" / "info" / "attributes").write_text("*.py diff=owner\n")


def hostile_config(repo, *knobs):
    """The owner's own git config in the clone `repo`, as a night meets it: each of `knobs`
    (all when none), set where the owner sets it, in the repo's config:
    - hooks: core.hooksPath to hooks that fail (pre-commit, commit-msg, pre-push, pre-rebase);
    - gpgsign: commit.gpgsign with a gpg that can't sign (no pinentry);
    - noprefix: diff.noprefix; color: color.ui=always; quotepath: core.quotePath."""
    knobs = knobs or ("hooks", "gpgsign", "noprefix", "color", "quotepath")
    tools = Path(repo).parent / "owner-git"  # beside the clone: it goes with the test's folder
    tools.mkdir(exist_ok=True)
    for name, text in (
        ("pre-commit", FAILING_HOOK),
        ("commit-msg", FAILING_HOOK),
        ("pre-push", FAILING_HOOK),
        ("pre-rebase", FAILING_HOOK),
        ("gpg", FAILING_GPG),
    ):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    settings = {
        "hooks": [("core.hooksPath", str(tools))],
        "gpgsign": [("commit.gpgsign", "true"), ("gpg.program", str(tools / "gpg"))],
        "noprefix": [("diff.noprefix", "true")],
        "color": [("color.ui", "always")],
        "quotepath": [("core.quotePath", "true")],
    }
    for knob in knobs:
        for key, value in settings[knob]:
            git("config", key, value, cwd=repo)
