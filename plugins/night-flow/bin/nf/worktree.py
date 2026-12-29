"""The worktree a run's agents work in, from ready (envFiles, then setup) to closed."""

import shutil

from .agent import fenced_env
from .outside import Stop


def ready(night, n, name, branch, sha):
    """A fresh worktree `name` in the night folder, on a new `branch` at `sha`, ready for ticket
    `n`'s agents: each git-ignored file of the checkout that envFiles names is copied into it (a
    file not copied is an event), then the config's setup runs there in the agents' environment.
    A setup that fails raises Stop with its words: it is the owner's command, so it isn't tried
    again."""
    wt = night.folder / "wt" / name
    night.repo.open_worktree(wt, branch, sha)
    names = night.config["envFiles"]
    if names:
        out = night.repo.git(
            "ls-files", "-z", "--others", "--ignored", "--exclude-standard",
            "--", *(f":(literal){name}" for name in names),
        )  # fmt: skip
        ignored = set(out.split("\0"))
        for name in names:
            if name not in ignored or not (night.repo.top / name).is_file():
                night.events.log(n, "env file not copied", file=name)
                continue
            (wt / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(night.repo.top / name, wt / name)
    setup, env = night.config["setup"], fenced_env(night.folder, n, wt)
    if setup:
        try:
            night.outside.call("sh", ["-c", setup], cwd=wt, env=env, check=True)
        except Stop as e:
            raise Stop(f"setup failed: {e.words}", f"setup failed: {e.same}") from None
    return wt


def closed(night, n, wt):
    """Close the merged `n`'s worktree `wt`: one left behind is no stop."""
    try:
        night.repo.close_worktree(wt)
    except Stop as e:
        night.events.log(n, "worktree kept", words=e.words)
