"""Reading a worktree's history through git: which files commits changed, a file's lines at
a commit, and a diff the protected lines are read from."""

from . import process


class DiffFailed(RuntimeError):
    """A `git diff` the protected lines are read from failed: without it the script can't tell
    which lines to protect, so its ticket stops (#368)."""


def git_diff(wt, *args):
    """`git diff args` in `wt`, its output as is: process.run strips it, and a guarded last
    line's trailing spaces count. Throw DiffFailed if it fails: an empty diff would turn the
    guard off quietly (#368)."""
    cmd = ("git", "diff", *args)
    r = process.try_run(*cmd, cwd=wt)
    if r.returncode:
        raise DiffFailed(f"{' '.join(cmd)} failed: {(r.stderr or r.stdout).strip()[-500:]}")
    return r.stdout


def changed_files(wt, since, until="HEAD"):
    """The files the commits `since..until` added, changed or deleted, a rename as both."""
    try:
        names = process.run(
            "git", "diff", "--name-only", "--no-renames", f"{since}..{until}", cwd=wt
        )
    except RuntimeError as e:  # the guard reads this list too
        raise DiffFailed(str(e)) from e
    return [f for f in names.splitlines() if f]


def held(wt, ref, name):
    """File `name` exists at commit `ref`."""
    return process.try_run("git", "cat-file", "-e", f"{ref}:{name}", cwd=wt).returncode == 0


def lines_at(wt, ref, name):
    """File `name`'s lines at commit `ref`, or none where it doesn't exist."""
    r = process.try_run("git", "show", f"{ref}:{name}", cwd=wt)
    return [] if r.returncode else r.stdout.splitlines()
