"""A ticket's branch: what the script does to it outside an agent run."""

import re

from .. import process
from ..git import worktrees
from ..github.issues import signed
from ..kinds import StopKind
from ..stops import CommandFailed, NetworkError, Reason, TicketStop
from ..text import clip, run_ids

# git's word for deleting a branch GitHub doesn't have (any more)
GONE = re.compile(r"remote ref does not exist", re.I)

LOG_END = 20000  # the characters of a failed log the CI fix gets, from its end
# the only branches night-flow pushes, each into the night branch by its PR (PRINCIPLES.md)
OWN_BRANCHES = ("ticket/", "review-fix/")
# git's words for a push GitHub's rules refused (a ruleset's GH013, protected branch GH006, a
# hook that declined it): that branch's ticket can't go on, the others can (#487)
RULE_REJECTED = re.compile(r"GH0\d\d|rule violations|declined|protected branch", re.I)
# a --force-with-lease that no longer holds: the branch moved on GitHub since the last push
STALE = re.compile(r"stale info|fetch first", re.I)
# GitHub took the push and failed on its side (an internal error): no answer about the push
SERVER_REJECTED = re.compile(r"\[remote rejected\]", re.I)


def replay(ticket, onto):
    """The rebase's arguments for `ticket`'s branch onto `onto`. A kept branch (#448) still on
    the commit it sat on in its earlier night, which tonight's branch doesn't hold, moves only
    its own commits from there: never the earlier night's other tickets."""
    base, wt = ticket.kept_base, ticket.worktree
    if base and ancestor(base, "HEAD", wt) and not ancestor(base, onto, wt):
        return ("--onto", onto, base)
    return (onto,)


def ancestor(commit, of, wt):
    """Whether `commit` is in the history of `of`, in worktree `wt`."""
    return process.try_run("git", "merge-base", "--is-ancestor", commit, of, cwd=wt).returncode == 0


class TicketBranch:
    """A ticket's branch, as the glossary's ticket branch: each method
    does one thing to it outside an agent run (a rebase, a push, its PR, its failed checks'
    logs, its branches and worktree once the CI wait merged it) and reports; the flow decides
    what comes next."""

    def __init__(self, view, github, folder, of):
        self.view, self.github, self.folder = view, github, folder
        self.base = of.base  # from the night's settings (a NightOf)

    def rebase_onto_night(self, ticket):
        """Start rebasing `ticket`'s branch onto the night branch. Return None if it went
        through on its own, else the files it stopped on, with the rebase left for its agent
        (#322)."""
        self.view.doing(f"rebasing onto {self.base}")
        process.run("git", "fetch", "origin", self.base)
        onto, wt = f"origin/{self.base}", ticket.worktree
        # never the owner's commit signing or hooks: either can wait on a person (#464)
        rebase = ("git", "-c", "commit.gpgsign=false", "rebase", "--no-verify")
        if process.try_run(*rebase, *replay(ticket, onto), cwd=wt).returncode == 0:
            return None
        return process.run("git", "diff", "--name-only", "--diff-filter=U", cwd=wt).split()

    def abort_rebase(self, ticket):
        """Abort a rebase left in `ticket`'s worktree, so the branch is as it was."""
        process.try_run("git", "rebase", "--abort", cwd=ticket.worktree)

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
        """Push `ticket`'s branch; return the head commit pushed. Only night-flow's own
        branches: the night branch and the default branch change only through PRs (#440)."""
        if not ticket.branch.startswith(OWN_BRANCHES):
            raise RuntimeError(
                f"night-flow pushes only its {' and '.join(OWN_BRANCHES)} branches, "
                f"never {ticket.branch}"
            )
        self.view.doing("pushing" if ticket.pr else "pushing and opening its PR")
        branch = f"HEAD:refs/heads/{ticket.branch}"
        # --no-verify: no owner's pre-push hook, which can fail or wait on a person (#464)
        try:
            process.run(
                "git",
                "push",
                "--no-verify",
                "--force-with-lease",
                "origin",
                branch,
                cwd=ticket.worktree,
            )
        except NetworkError:
            raise
        except RuntimeError as e:
            raise push_error(ticket.branch, e) from e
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
            safe_to_repeat=False,
        )

    def open_pr_of(self, branch):
        """The open PR of `branch` ({url, statusCheckRollup}), or None (#447)."""
        found = self.github.json(
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "open",
            "--limit",
            "1",
            "--json",
            "url,statusCheckRollup",
        )
        return found[0] if found else None

    def retarget(self, url):
        """Point the open PR at `url` at tonight's night branch: a kept PR from an earlier
        night merges into this one (#448)."""
        self.github.gh("pr", "edit", url, "--base", self.base)

    def pushed(self, branch):
        """Whether `branch` is on GitHub (#447)."""
        return bool(process.run("git", "ls-remote", "origin", f"refs/heads/{branch}").strip())

    def edit_body(self, ticket, body):
        """Replace the body of `ticket`'s open PR with `body`."""
        self.github.gh("pr", "edit", ticket.pr, "--body", signed(body))

    def merged(self, ticket):
        """`ticket`'s PR merged: its branch on GitHub, its worktree and its local branch go.
        A branch on GitHub would keep a partial or reopened ticket from running again (#385);
        one already gone (a repo that deletes head branches itself) is no matter."""
        self.remove(ticket.branch, ticket.worktree)

    def remove(self, branch, worktree):
        """`branch` on GitHub, then `worktree`, then the local `branch` go: in that order, as
        git won't delete a branch a worktree has checked out (#179). One already gone is no
        matter; no `branch` (a ticket stopped before it had one) leaves only the worktree."""
        if branch:
            self.delete_on_github(branch)
        worktrees.close_worktree(worktree, self.folder.worktrees)
        if branch:
            process.try_run("git", "branch", "-D", branch)

    def delete_on_github(self, branch):
        """Delete `branch` on GitHub, with one more try. One GitHub keeps is logged, as it
        keeps its ticket not ready while it stays (#484 L9)."""
        for _ in range(2):
            r = process.try_run("git", "push", "--no-verify", "origin", "--delete", branch)
            err = str(r.stderr or r.stdout or "").strip()
            if r.returncode == 0 or GONE.search(err):  # already gone: no matter
                return
        err = clip(err, 200)
        self.github.log(
            f"branch {branch} can't be deleted on GitHub ({err}): its ticket is not ready "
            "while it stays; delete it by hand"
        )

    def failed_logs(self, failed):
        """(check name, the end of its failed log) for each of the `failed` checks, in order
        (two workflows may each have a job of the same name): each Actions job's
        own log, found by the job id in its link, since a matrix or reusable workflow's check
        is named unlike its job; a link with a run and no job, the run's failed log; another
        app's check or a status, "" (no Actions log)."""
        out = []
        for c in failed:
            job = re.search(r"/actions/runs/\d+/job/(\d+)", c["link"])
            if job:
                args = ("run", "view", "--job", job.group(1), "--log-failed")
            elif run_ids([c]):
                args = ("run", "view", run_ids([c])[0], "--log-failed")
            else:
                out.append((c["name"], ""))
                continue
            out.append((c["name"], self.github.try_gh(*args)[-LOG_END:]))
        return out


def push_error(branch, error):
    """The error for a push of `branch` that failed with `error` (git's whole output): a
    TicketStop when GitHub's rules refused it (#487), with GitHub's words, or when the branch
    moved on GitHub since night-flow last pushed it; a NetworkError when GitHub failed on its
    side; else `error` as it was."""
    err = error.output if isinstance(error, CommandFailed) else str(error)
    if RULE_REJECTED.search(err):
        why = clip(push_answer(err))
        return TicketStop(
            Reason(StopKind.PUSH_REJECTED, f"GitHub rejected the push of {branch}: {why}")
        )
    if STALE.search(err):
        return TicketStop(
            Reason(
                StopKind.CHANGED_BY_PERSON,
                f"{branch} moved on GitHub since night-flow last pushed it, so its push "
                "would overwrite someone's commits",
            )
        )
    if SERVER_REJECTED.search(err):
        return NetworkError(f"git push failed: {clip(push_answer(err))}")
    return error


def push_answer(text):
    """What GitHub and git said in the output `text` of a rejected push, whatever the order
    git prints it in: GitHub's `remote:` lines, then git's `! [remote rejected]` or
    `! [rejected]` lines, joined; the whole text when it has neither."""
    lines = [x.strip() for x in text.splitlines()]
    remote = [x[len("remote:") :].strip() for x in lines if x.startswith("remote:")]
    said = [x for x in remote if x] + [x for x in lines if x.startswith("!")]
    return "; ".join(said) or text.strip()


def foreign(url, sha):
    """A stop for a commit on a ticket's branch that night-flow didn't make (#146)."""
    return Reason(
        StopKind.CHANGED_BY_PERSON,
        f"{url} not merged: its branch has commit {sha[:7]}, which night-flow didn't push",
    )
