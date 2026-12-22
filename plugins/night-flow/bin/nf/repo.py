"""The repo through git, through the gateway: the night's branches, worktrees and pushes."""

import collections
import contextlib
import shutil
from pathlib import Path

from .outside import Stop

HANDOFF = ".night-flow"  # the handoff folder in each worktree, kept out of git
# where a branch stands in its worktree: its name, its commit, and the commit `onto` that the
# rebase in progress there goes onto, "" when none is
Place = collections.namedtuple("Place", "branch sha onto")
# kept out of git too: what setup and the agents add to a worktree, a venv and Python bytecode
EXCLUDED = (f"{HANDOFF}/", ".venv/", "__pycache__/")
GOING = ("rebase-merge", "rebase-apply", "MERGE_HEAD")  # git's marks of a rebase or merge


def moved(branch, at, left):
    """The Stop for `branch`, which origin has at `at` ("": not at all) though night-flow left it
    at `left` ("": it never pushed it): only someone else moves it, and waiting won't undo that."""
    did = f"pushed to {branch}, now at {at[:7]} on origin" if at else f"deleted {branch} on origin"
    was = f"left it at {left[:7]}" if left else "had not pushed it yet"
    return Stop(f"someone else {did}; night-flow {was}")


class Repo:
    """The checkout at `top`, through `outside` (an nf.outside.Outside)."""

    def __init__(self, outside, top):
        self.outside, self.top = outside, Path(top)

    def git(self, *args, cwd=None):
        return self.outside.call("git", args, cwd=cwd or self.top).strip()

    def origin_url(self):
        return self.git("remote", "get-url", "origin")

    def on_origin(self, branch):
        """The commit origin has `branch` at, or "" when it has none."""
        found = self.git("ls-remote", "--heads", "origin", f"refs/heads/{branch}")
        return found.partition("\t")[0]

    def still_ours(self, branch, sha):
        """Stop unless origin has `branch` at `sha`, where night-flow left it."""
        at = self.on_origin(branch)
        if at != sha:
            raise moved(branch, at, sha)

    def fetch(self, branch):
        """origin's `branch` as origin/<branch>; return its head."""
        self.git("fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
        return self.git("rev-parse", f"refs/remotes/origin/{branch}")

    def open_night(self, branch, tag, sha):
        """Create the night branch and its start tag at `sha` on origin, both or neither."""
        refs = (f"{sha}:refs/heads/{branch}", f"{sha}:refs/tags/{tag}")
        self.pushed(["push", "-q", "--atomic", "origin", *refs], branch, "", sha)

    def open_worktree(self, wt, branch, base):
        """A fresh worktree at `wt` on a new `branch` from `base`, its handoff folder (and
        EXCLUDED's others) out of git;
        git first forgets a worktree whose folder is gone."""
        self.git("worktree", "prune")
        self.git("worktree", "add", "-q", "-B", branch, str(wt), base)
        exclude = self.top / self.git("rev-parse", "--git-common-dir") / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        keep = {"encoding": "utf-8", "errors": "surrogateescape"}  # the owner's bytes as they are
        have = exclude.read_text(**keep) if exclude.exists() else ""
        new = [x for x in EXCLUDED if x not in have.splitlines()]
        if new:
            exclude.write_text("\n".join([have.rstrip(), *new, ""]).lstrip(), **keep)

    def free(self, branch, nights, kept):
        """Let go of `branch` in each worktree under `nights` that a night left on it, so a new
        worktree can have it: one with nothing but the commit `kept`, which GitHub keeps, goes;
        any other keeps its commit and files, a merge or rebase in progress ended as it stands.
        The owner's own worktrees stay on it, and git says so."""
        listed = self.git("worktree", "list", "--porcelain").split("\n\n")
        for lines in (x.splitlines() for x in listed):
            wt = Path(lines[0].partition(" ")[2])
            if Path(nights).resolve() not in wt.resolve().parents or not (wt / ".git").exists():
                continue
            if "detached" in lines and self.going(wt).startswith("rebase"):
                if self.place(wt).branch != branch:
                    continue
                self.git("rebase", "--quit", cwd=wt)  # git counts its branch as in use
            elif f"branch refs/heads/{branch}" not in lines:
                continue
            self.git("update-ref", "--no-deref", "HEAD", self.head(wt), cwd=wt)
            if self.head(wt) == kept:
                with contextlib.suppress(Stop):  # git's refusal: files not committed
                    args = ["worktree", "remove", str(wt)]
                    self.outside.call("git", args, cwd=self.top, check=True)

    def remove(self, branch, sha, once=False):
        """Take `branch` off origin if it is still at `sha` there ("": it has none), and forget
        where git last saw it, which the next push's lease goes by. With `once`, a failure isn't
        tried again."""
        ref = f"refs/heads/{branch}"
        if sha:
            args = ["push", "-q", f"--force-with-lease={ref}:{sha}", "origin", f":{ref}"]
            self.pushed(args, branch, sha, "", once=once)
        self.git("update-ref", "-d", f"refs/remotes/origin/{branch}")

    def drop(self, branch):
        """Delete the checkout's own `branch`, unless a worktree of the owner's is on it."""
        with contextlib.suppress(Stop):
            self.outside.call("git", ["branch", "-D", branch], cwd=self.top, check=True)

    def undo(self, wt):
        """Worktree `wt` as its last commit has it; the files git ignores stay."""
        self.git("reset", "-q", "--hard", cwd=wt)
        self.git("clean", "-fdq", cwd=wt)

    def close_worktree(self, wt):
        self.git("worktree", "remove", "--force", str(wt))
        shutil.rmtree(wt, ignore_errors=True)

    def place(self, wt):
        """The Place of the branch in `wt`."""
        going = self.going(wt)
        if not going:
            return Place(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt), self.head(wt), "")
        marks = Path(self.git("rev-parse", "--absolute-git-dir", cwd=wt)) / going
        name, sha, onto = (
            (marks / x).read_text().strip() for x in ("head-name", "orig-head", "onto")
        )
        return Place(name[len("refs/heads/") :], sha, onto)

    def anew(self, wt, place):
        """A fresh worktree at `wt` with its branch back at `place`'s commit, whatever a killed
        run left in the old one: its files, its commits, a rebase, and git's locks on it and on
        the branch. The rebase of `place` isn't started."""
        shutil.rmtree(wt, ignore_errors=True)  # its git folder goes in open_worktree
        common = self.top / self.git("rev-parse", "--git-common-dir")
        (common / "refs" / "heads" / f"{place.branch}.lock").unlink(missing_ok=True)
        self.open_worktree(wt, place.branch, place.sha)

    def head(self, wt):
        return self.git("rev-parse", "HEAD", cwd=wt)

    def unclean(self, wt, branch):
        """What keeps worktree `wt` from being pushed as it is, in git's words: changes not
        committed, a rebase or merge in progress, or another branch checked out; "" when none."""
        going = self.going(wt)
        if going:
            return f"git has {going} in progress"
        on = self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt)
        if on != branch:
            return f"the worktree is on {on}, not {branch}"
        changed = self.git("status", "--porcelain", cwd=wt)
        return f"not committed:\n{changed}" if changed else ""

    def going(self, wt):
        """git's mark of a rebase or merge in progress in worktree `wt`, or "" when none."""
        git_dir = Path(self.git("rev-parse", "--absolute-git-dir", cwd=wt))
        return next((d for d in GOING if (git_dir / d).exists()), "")

    def rebase(self, wt, onto):
        """Rebase the branch in `wt` onto `onto`; return the files git stopped on with a
        conflict, the rebase left in progress, or None when it finished."""
        try:
            self.outside.call("git", ["rebase", "-q", onto], cwd=wt, check=True)
        except Stop:
            if not self.going(wt):
                raise
            return self.git("diff", "--name-only", "--diff-filter=U", cwd=wt).split()
        return None

    def diff(self, wt, base):
        """The branch's own change since it left `base`."""
        return self.git("diff", f"{base}...HEAD", cwd=wt)

    def changed(self, wt, commits, only="ADM"):
        """The files the commits `commits` (a git range) changed, as git names them: only
        those git marks with a letter of `only` (A added, D deleted, M modified)."""
        args = ["diff", "--name-only", "--no-renames", f"--diff-filter={only}", "-z", commits]
        out = self.outside.call("git", args, cwd=wt)
        return [name for name in out.split("\0") if name]

    def push(self, wt, branch):
        """Push `branch` from `wt` to origin, only over what this night last saw there."""
        args = ["push", "-q", "--force-with-lease", "origin", f"HEAD:refs/heads/{branch}"]
        seen = ("for-each-ref", "--format=%(objectname)", f"refs/remotes/origin/{branch}")
        self.pushed(args, branch, self.git(*seen), self.head(wt), wt)

    def pushed(self, args, branch, left, sha, wt=None, once=False):
        """git `args`, a push that moves `branch` on origin from `left`, where this night last saw
        it, to `sha` ("": not there). One that landed and errored is found there, not sent again;
        a branch someone else moved meanwhile is a Stop at once, and with `once` so is any
        failure."""

        def refused(_):
            at = self.on_origin(branch)
            if at not in (left, sha):
                raise moved(branch, at, left)
            return once and at != sha

        def look():
            if self.on_origin(branch) != sha:
                return None
            if sha:  # git may not have noted a push it saw fail, and the next one's lease reads it
                self.git("update-ref", f"refs/remotes/origin/{branch}", sha)
            return ""

        self.outside.call("git", args, cwd=wt or self.top, check=refused, look=look)
