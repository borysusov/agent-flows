"""A ticket's branch on GitHub: its rebase, its push and PR, a look at its checks, its merge."""

from .core import METHOD_REFUSED, POLL, UNMERGEABLE
from .errors import NetworkError
from .issues import body_hash
from .kinds import Reason
from .process import clock, pause, run, try_run
from .shipping import foreign
from .text import clip, names, pr_number, run_ids, who
from .worktrees import close_worktree


class Shipper:
    """A ticket's branch on GitHub: its rebase, its push and PR, a look at its checks, its
    merge. Each method does one thing and reports; the flow decides what comes next."""

    def __init__(self, night):
        self.night = night  # its records, its GitHub, its settings and its view

    def rebase_onto_night(self, ticket):
        """Rebase `ticket`'s branch onto the night branch: True if it went through on its own,
        else False, with the rebase aborted."""
        self.night.view.doing(f"rebasing onto {self.night.base}")
        run("git", "fetch", "origin", self.night.base)
        onto = f"origin/{self.night.base}"
        if try_run("git", "rebase", onto, cwd=ticket.worktree).returncode == 0:
            return True
        try_run("git", "rebase", "--abort", cwd=ticket.worktree)
        return False

    def on_night_branch(self, ticket):
        """Whether `ticket`'s branch sits on the night branch now."""
        onto = f"origin/{self.night.base}"
        r = try_run("git", "merge-base", "--is-ancestor", onto, "HEAD", cwd=ticket.worktree)
        return r.returncode == 0

    def foreign_push(self, branch, pr, own):
        """Before a push: a stop if the ticket's branch on GitHub has a head night-flow didn't
        push (a person's commit), else None (#146)."""
        if not pr:
            return None
        line = run("git", "ls-remote", "origin", f"refs/heads/{branch}")
        sha = line.split()[0] if line.strip() else ""
        return foreign(pr, sha) if sha and sha not in own else None

    def push(self, ticket):
        """Push `ticket`'s branch; return the head commit pushed."""
        self.night.view.doing("pushing" if ticket.pr else "pushing and opening its PR")
        branch = f"HEAD:refs/heads/{ticket.branch}"
        run("git", "push", "--force-with-lease", "origin", branch, cwd=ticket.worktree)
        return run("git", "rev-parse", "HEAD", cwd=ticket.worktree)

    def open_pr(self, ticket, title, body):
        """Open `ticket`'s PR into the night branch; return its URL."""
        pr = self.night.github.gh(
            "pr",
            "create",
            "--base",
            self.night.base,
            "--head",
            ticket.branch,
            "--title",
            title,
            "--body",
            self.night.signed(body),
            retry=False,
        )
        self.night.log(f"{who(ticket.number)} PR {pr}")
        return pr

    def merged(self, ticket):
        """`ticket`'s PR merged: its worktree and its local branch go."""
        close_worktree(ticket.worktree, self.night.state / "wt")
        try_run("git", "branch", "-D", ticket.branch)

    def failed_logs(self, failed):
        """The logs of the `failed` checks' runs, the end of each."""
        return "\n".join(
            self.night.github.quiet("run", "view", run_id, "--log-failed")[-20000:]
            for run_id in run_ids(failed)
        )

    # -- the CI wait's look --------------------------------------------------
    def gates(self):
        """(required, only) for the CI wait: the checks a ruleset, branch protection or the
        config requires, and, with requiredChecks set in the per-repo file, only those (#117)."""
        required = self.night.cfg["requiredChecks"] or []
        # names set in the per-repo file narrow the list; from GitHub's rules they only add to it
        only = required if self.night.sources.get("requiredChecks") == "per-repo" else None
        return required, only

    def look(self, pr):
        """One `gh pr view` of the PR's state and checks: (what GitHub says, seconds it took).
        A NetworkError throws."""
        asked = clock()
        v = self.night.github.json(
            "pr", "view", pr, "--json", "state,mergeStateStatus,headRefOid,statusCheckRollup"
        )
        return v, clock() - asked

    def outside(self, n, checks):
        """The checks outside the gate (not Actions) on ticket `n`'s PR, for the report."""
        if isinstance(n, int):
            self.night.record(n, outsideChecks=[f"{c} ({b})" for c, b in checks])

    def rerun(self, pr, failed):
        """Re-run the `failed` checks' runs once."""
        for run_id in run_ids(failed):
            self.night.github.gh("run", "rerun", run_id, "--failed")
        # no gap yet: a red the re-run turns green was a flaky test (#248)
        self.night.note(f"{pr} CI red ({names(failed)}), re-running once")

    def waiting(self, state):
        """What the CI wait shows on the board between looks."""
        outside = ", ".join(f"{c} {b}" for c, b in state["outside"])
        self.night.view.doing(state["doing"] + (f" (not gating: {outside})" if outside else ""))

    def offline(self, pr, error):
        """A GitHub call in the CI wait still failed on the network after its tries: log it,
        show it on the board, and wait a poll before the next look (#290)."""
        self.night.log(f"{pr}: GitHub out of reach, waiting for GitHub ({clip(str(error), 120)})")
        self.night.view.doing(f"waiting for GitHub on PR {pr_number(pr)}")
        pause(POLL)

    def issue_changed(self, n, pr):
        """Before a ticket's PR merges: a stop if its issue text changed after the night's
        snapshot (the ticket was built from the old text), else None (#146)."""
        was = (self.night.snap or {}).get("bodies", {}).get(str(n))
        if not isinstance(n, int) or not was:
            return None
        body = self.night.github.json("issue", "view", str(n), "--json", "body")["body"]
        if body_hash(body) == was:
            return None
        return Reason("edited", f"{pr} not merged: the issue changed while the ticket ran")

    def merge(self, pr, sha):
        """Merge the PR, only if its head is still `sha`, by the first method the repo allows
        (rebase, then squash, then a merge commit). Return None, or GitHub's reason it refused.
        A NetworkError throws: the merge may have gone through, so it is no refusal."""
        method = self.night.methods[0]
        while True:
            try:
                self.night.github.gh(
                    "pr", "merge", pr, f"--{method}", "--match-head-commit", sha, retry=False
                )
                return None
            except NetworkError:  # it may have gone through: the CI wait's next look tells
                raise
            except RuntimeError as e:
                error = str(e).split(" failed: ", 1)[-1]
            now_ = self.night.methods.refused(method) if METHOD_REFUSED.search(error) else None
            if now_ is None:
                return clip(error)
            if now_ != method:
                self.night.log(f"GitHub refused {method} merging here: night PRs merge with {now_}")
            method = now_

    def merge_refused(self, pr, error):
        """Log GitHub's refusal. One that calls the PR not mergeable is a conflict, which the
        rebase that follows logs and handles: no gap of its own (#227)."""
        kind = None if UNMERGEABLE.search(error) else "unmerged"
        self.night.note(f"{pr} merge refused: {error}", warn=True, kind=kind)
