"""What an agent run stopped in the middle left half done in its worktree: git's index lock, and
a rebase or merge it started (#465)."""

from pathlib import Path

from .. import process

# the file or folder git keeps for each operation in progress, and the command that ends it
IN_PROGRESS = {
    "rebase": (("rebase-merge", "rebase-apply"), ("rebase", "--abort")),
    "merge": (("MERGE_HEAD",), ("merge", "--abort")),
}


def in_progress(wt):
    """The git operations in progress in the worktree `wt` (a set of IN_PROGRESS's names);
    none where git can't say."""
    return {op for op, (paths, _) in IN_PROGRESS.items() if any(_there(wt, p) for p in paths)}


def undo_half_done(wt, before):
    """Put back what a stopped run left in the worktree `wt`: git's index lock (no git runs
    there now), and each operation in progress that wasn't there `before` (in_progress()
    then). A rebase the script started for the run stays. Return what it did, in words."""
    done = []
    if _there(wt, "index.lock"):
        (git_folder(wt) / "index.lock").unlink(missing_ok=True)
        done.append("removed git's index lock")
    for op in sorted(in_progress(wt) - before):
        process.try_run("git", *IN_PROGRESS[op][1], cwd=wt)
        done.append(f"aborted a {op}")
    return done


def _there(wt, name):
    folder = git_folder(wt)
    return folder is not None and (folder / name).exists()


def git_folder(wt):
    """The worktree `wt`'s own git folder: its .git, or the folder a linked worktree's .git
    file names; None outside a repo. Read from the files, so it runs no git."""
    if not wt:
        return None
    wt = Path(wt)
    dot = wt / ".git"
    if dot.is_dir():
        return dot
    try:
        text = dot.read_text()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    folder = Path(text[len("gitdir:") :].strip())
    return folder if folder.is_absolute() else wt / folder
