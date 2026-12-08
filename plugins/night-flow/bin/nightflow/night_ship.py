"""A ticket's branch: its rebase, its push and PR, and its worktree once merged."""

from . import process, worktrees
from .ci_wait import foreign
from .issues import signed
from .text import run_ids


class Shipper:
    """A ticket's branch: its rebase, its push and PR, the logs of its failed checks, and its
    worktree once merged (the CI wait merges it). Each method does one thing and reports; the
    flow decides what comes next."""

    def __init__(self, view, github, folder, base):
        self.view, self.github, self.folder, self.base = view, github, folder, base

    def rebase_onto_night(self, ticket):
        """Rebase `ticket`'s branch onto the night branch: True if it went through on its own,
        else False, with the rebase aborted."""
        self.view.doing(f"rebasing onto {self.base}")
        process.run("git", "fetch", "origin", self.base)
        onto = f"origin/{self.base}"
        if process.try_run("git", "rebase", onto, cwd=ticket.worktree).returncode == 0:
            return True
        process.try_run("git", "rebase", "--abort", cwd=ticket.worktree)
        return False

    def on_night_branch(self, ticket):
        """Whether `ticket`'s branch sits on the night branch now."""
        onto = f"origin/{self.base}"
        r = process.try_run("git", "merge-base", "--is-ancestor", onto, "HEAD", cwd=ticket.worktree)
        return r.returncode == 0

    def foreign_push(self, branch, pr, own):
        """Before a push: a stop if the ticket's branch on GitHub has a head night-flow didn't
        push (a person's commit), else None (#146)."""
        if not pr:
            return None
        line = process.run("git", "ls-remote", "origin", f"refs/heads/{branch}")
        sha = line.split()[0] if line.strip() else ""
        return foreign(pr, sha) if sha and sha not in own else None

    def push(self, ticket):
        """Push `ticket`'s branch; return the head commit pushed."""
        self.view.doing("pushing" if ticket.pr else "pushing and opening its PR")
        branch = f"HEAD:refs/heads/{ticket.branch}"
        process.run("git", "push", "--force-with-lease", "origin", branch, cwd=ticket.worktree)
        return process.run("git", "rev-parse", "HEAD", cwd=ticket.worktree)

    def open_pr(self, ticket, title, body):
        """Open `ticket`'s PR into the night branch; return its URL."""
        return self.github.gh(
            "pr",
            "create",
            "--base",
            self.base,
            "--head",
            ticket.branch,
            "--title",
            title,
            "--body",
            signed(body),
            retry=False,
        )

    def merged(self, ticket):
        """`ticket`'s PR merged: its worktree and its local branch go."""
        worktrees.close_worktree(ticket.worktree, self.folder.worktrees)
        process.try_run("git", "branch", "-D", ticket.branch)

    def failed_logs(self, failed):
        """The logs of the `failed` checks' runs, the end of each."""
        return "\n".join(
            self.github.quiet("run", "view", run_id, "--log-failed")[-20000:]
            for run_id in run_ids(failed)
        )
