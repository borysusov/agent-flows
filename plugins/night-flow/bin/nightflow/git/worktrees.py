"""A night's git worktrees: where they go, how they open and close, and what a command inside one
runs with."""

import collections
import os
import shutil
import sys
from pathlib import Path

from .. import process
from ..core import VENV

NO_BYTECODE = {"PYTHONDONTWRITEBYTECODE": "1"}  # no __pycache__ an agent could commit


def worktree_env(wt, environ=None):
    """What a command in the worktree `wt` runs with, on top of the environment: never the
    owner's active venv, whose packages may import the main checkout's code; once its setup
    made the worktree's own VENV, that venv first on PATH and the worktree's code on
    PYTHONPATH (#116); then each <folder>/VENV/bin a monorepo's setup made (#361). A None
    value takes a variable out."""
    environ = os.environ if environ is None else environ
    owner = environ.get("VIRTUAL_ENV")
    path = [
        p
        for p in environ.get("PATH", "").split(os.pathsep)
        if p and not (owner and Path(p) == Path(owner) / "bin")
    ]
    path = [*_folder_venv_bins(wt), *path]
    venv = Path(wt) / VENV
    if not (venv / "bin" / "python").exists():
        return {"VIRTUAL_ENV": None, "PATH": os.pathsep.join(path), **NO_BYTECODE}
    # its own code first, also from a test file in a subfolder (src/ for a src layout)
    code = [str(d) for d in (Path(wt), Path(wt) / "src") if d.is_dir()]
    return {
        "VIRTUAL_ENV": str(venv),
        "PATH": os.pathsep.join([str(venv / "bin"), *path]),
        "PYTHONPATH": os.pathsep.join(code),
        **NO_BYTECODE,
    }


def _folder_venv_bins(wt):
    """The bin folder of each VENV one folder down in the worktree `wt`, such as api/.venv/bin,
    once its setup made its python; not in a dot-folder such as .night-flow/."""
    found = sorted(Path(wt).glob(f"*/{VENV}/bin/python"))
    return [str(py.parent) for py in found if not py.parents[2].name.startswith(".")]


def setup_env(wt):
    """worktree_env() for `setup`: poetry makes its venv in the worktree, like uv and pip."""
    return {**worktree_env(wt), "POETRY_VIRTUALENVS_IN_PROJECT": "true"}


def copy_env_files(top, wt, names):
    """Copy the git-ignored files `names` (paths from the root, the envFiles setting) from the
    checkout `top` into the worktree `wt`, where the tests may need them (#263). None by
    default: a local env file may hold real secrets or point at real data (#419). Return the
    names copied and the names skipped: missing, or not ignored by git, so they could be
    committed."""
    if not names:
        return [], []
    found = process.run(
        *("git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard"),
        *("--", *(f":(literal){rel}" for rel in names)),
        cwd=top,
    )
    ignored = set(filter(None, found.split("\0")))
    copied = [rel for rel in names if rel in ignored and (Path(top) / rel).is_file()]
    for rel in copied:
        dest = Path(wt) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(top) / rel, dest)
    return copied, [rel for rel in names if rel not in copied]


def exclude_worktree_extras():
    """Keep what night-flow and the agents add to a worktree out of git, through the repo's
    info/exclude: the handoff folder (.night-flow/), Python venvs and bytecode. Called on every
    path that makes a worktree for an agent."""
    exclude = Path(process.run("git", "rev-parse", "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    have = exclude.read_text() if exclude.exists() else ""
    # a Python worktree's venvs in any folder and its bytecode, too (#116, #361)
    for folder in (".night-flow/", f"{VENV}/", "__pycache__/"):
        if folder not in have.splitlines():
            with open(exclude, "a") as f:
                f.write(f"\n{folder}\n")


def in_night(wt, root):
    """`wt` resolves to a folder inside `root`, the night's own <state>/wt/ (not `root` itself)."""
    wt, root = Path(wt).resolve(), Path(root).resolve()
    return wt != root and root in wt.parents


def close_worktree(wt, root):
    """Remove the worktree at `wt`, and its folder even if git didn't know it as a worktree
    (a leftover of an earlier run). Only inside `root`, the night's own <state>/wt/: any other
    path, such as the checkout itself passed by mistake, is left as it is, by git too."""
    if not in_night(wt, root):
        return
    process.try_run("git", "worktree", "remove", "--force", str(wt))
    shutil.rmtree(wt, ignore_errors=True)


def open_worktree(wt, root, *add):
    """A fresh worktree at `wt`, inside `root` (`add`: `git worktree add`'s other arguments):
    whatever an earlier run left there goes first, so a stale folder doesn't stop the night."""
    if not in_night(wt, root):
        raise RuntimeError(f"a night's worktree must be inside {root}, not at {wt}")
    close_worktree(wt, root)
    process.run("git", "worktree", "prune")
    process.run("git", "worktree", "add", *add[:-1], str(wt), add[-1])


def holders(branch):
    """The folders of the worktrees that have `branch` checked out."""
    found, path = [], None
    for line in process.run("git", "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line == f"branch refs/heads/{branch}":
            found.append(path)
    return found


def earlier_nights(wt, root):
    """`wt` is a worktree an earlier night left in its own wt/: a folder in a wt/ beside
    tonight's `root`, under the same repo's night folders, but not in `root` itself."""
    wt, root = Path(wt).resolve(), Path(root).resolve()
    theirs = wt.parent
    return (
        theirs != root and theirs.name == root.name and theirs.parent.parent == root.parent.parent
    )


def free_branch(branch, root):
    """Free `branch` for a worktree in tonight's `root` (<night folder>/wt/): a worktree an
    earlier night left that has it checked out goes, unless it has uncommitted changes (#436).
    Return the folder of the one kept, or None. A worktree outside the night folders is the
    owner's own: it stays, and `git worktree add` says so."""
    process.run("git", "worktree", "prune")
    for wt in holders(branch):
        if not earlier_nights(wt, root):
            continue
        if process.run("git", "status", "--porcelain", cwd=wt):
            return wt
        process.run("git", "worktree", "remove", "--force", str(wt))
    return None


def repo_top():
    """The root folder of the repo the command runs in."""
    return Path(process.run("git", "rev-parse", "--show-toplevel"))


def need_repo(cmd):
    """Outside a git repo, one line and exit 1, not a traceback."""
    if process.try_run("git", "rev-parse", "--show-toplevel").returncode:
        sys.exit(f"Run night-flow {cmd} --v1 from the root of the repo you want to build")


def head(wt):
    return process.run("git", "rev-parse", "HEAD", cwd=wt)


# where an agent run starts in a worktree: its HEAD `commit`, and the `untracked` files git
# doesn't ignore that are already there (setup's output, say): undo_to() keeps those
Mark = collections.namedtuple("Mark", "commit untracked")


def untracked(wt):
    """The untracked files in `wt` that git doesn't ignore, as paths from its root."""
    out = process.run("git", "ls-files", "--others", "--exclude-standard", "-z", cwd=wt)
    return frozenset(x for x in out.split("\0") if x)


def mark(wt):
    """Where an agent run starts in `wt`: a Mark."""
    return Mark(head(wt), untracked(wt))


def undo_to(wt, start):
    """Undo what an agent did in `wt` since `start` (a Mark): its commits and edits, and the
    untracked files it added. Ignored files and the untracked ones from before it stay."""
    process.run("git", "reset", "-q", "--hard", start.commit, cwd=wt)
    for path in sorted(untracked(wt) - start.untracked):
        (wt / path).unlink(missing_ok=True)
