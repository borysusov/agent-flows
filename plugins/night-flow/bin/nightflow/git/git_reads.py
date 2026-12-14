"""Reading a worktree's history through git: which files commits changed, a file's lines at
a commit, and a diff the protected lines are read from."""

from .. import process


class DiffFailed(RuntimeError):
    """A `git diff` the protected lines are read from failed: without it the script can't tell
    which lines to protect, so its ticket stops (#368)."""


def git_diff(wt, *args):
    """`git diff args` in `wt`, its output as is: a protected last line's trailing spaces
    count. Throw DiffFailed if it fails: an empty diff would turn the protected lines off
    quietly (#368)."""
    try:
        return process.run("git", "diff", *args, cwd=wt, strip=False)
    except RuntimeError as e:
        raise DiffFailed(str(e)) from e


def changed_files(wt, since, until="HEAD"):
    """The files the commits `since..until` added, changed or deleted, a rename as both: each
    path as it is, never quoted (-z, #484 L4)."""
    try:
        names = process.run(
            "git", "diff", "--name-only", "-z", "--no-renames", f"{since}..{until}", cwd=wt
        )
    except RuntimeError as e:  # the protected lines are read from this list too
        raise DiffFailed(str(e)) from e
    return [f for f in names.split("\0") if f]


def files_on_branch(wt, paths):
    """The `paths` that are files committed at HEAD in `wt`, in their order: never a folder, a
    file only on disk, or a pattern (#514)."""
    names = process.run("git", "ls-tree", "-r", "--name-only", "-z", "HEAD", cwd=wt)
    held = set(names.split("\0"))
    return [p for p in paths if p in held]


def held(wt, ref, name):
    """File `name` exists at commit `ref`."""
    return process.try_run("git", "cat-file", "-e", f"{ref}:{name}", cwd=wt).returncode == 0


def lines_at(wt, ref, name):
    """File `name`'s lines at commit `ref`, or none where it doesn't exist."""
    r = process.try_run("git", "show", f"{ref}:{name}", cwd=wt)
    return [] if r.returncode else r.stdout.splitlines()
