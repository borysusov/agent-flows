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
    """The files the commits `since..until` added, changed or deleted, a rename as both."""
    try:
        names = process.run(
            "git", "diff", "--name-only", "--no-renames", f"{since}..{until}", cwd=wt
        )
    except RuntimeError as e:  # the protected lines are read from this list too
        raise DiffFailed(str(e)) from e
    return [f for f in names.splitlines() if f]


def held(wt, ref, name):
    """File `name` exists at commit `ref`."""
    return process.try_run("git", "cat-file", "-e", f"{ref}:{name}", cwd=wt).returncode == 0


def lines_at(wt, ref, name):
    """File `name`'s lines at commit `ref`, or none where it doesn't exist."""
    r = process.try_run("git", "show", f"{ref}:{name}", cwd=wt)
    return [] if r.returncode else r.stdout.splitlines()


def changes_lines_at(wt, ref, since, name):
    """The commits `since..HEAD` remove or change a line file `name` had at commit `ref`: a
    line added after `ref` is not one of them (#437)."""
    old = set(lines_at(wt, ref, name))
    if not old:
        return False
    diff = git_diff(wt, "-U0", "--no-renames", f"{since}..HEAD", "--", name)
    _, _, hunks = diff.partition("\n@@")  # past the header and its "--- a/<name>" line
    return any(line[1:] in old for line in hunks.splitlines() if line.startswith("-"))
