"""Whether HEAD already holds a commit's change, as when a rebase drops a commit that became
empty because the branch it moved onto made the same change (#484 L12)."""

import tempfile
from pathlib import Path

from .. import process


def holds_change(wt, commit):
    """HEAD already holds the change of `commit`: its patch un-applies cleanly from HEAD's
    tree, checked in an index of its own, so the worktree's stays. A merge commit is never
    held: its patch says nothing of what it brought in."""
    parents = process.run("git", "rev-list", "--parents", "-n", "1", commit, cwd=wt).split()
    if len(parents) > 2:
        return False
    # as is: a trailing blank context line, and the blank line that ends a binary hunk, count
    patch = process.run("git", "diff-tree", "-p", "--binary", "--root", commit, cwd=wt, strip=False)
    if not patch.strip():
        return True  # a commit that changed nothing
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "patch").write_bytes(patch.encode())
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        process.run("git", "read-tree", "HEAD", cwd=wt, env=env)
        check = ("git", "apply", "--cached", "--check", "-R", str(Path(tmp) / "patch"))
        return process.try_run(*check, cwd=wt, env=env).returncode == 0
