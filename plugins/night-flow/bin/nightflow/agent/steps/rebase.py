"""The rebase step: resolve the conflicts of one branch's rebase onto the night branch."""

from ... import process
from ...git.held_changes import holds_change
from ...kinds import StopKind
from ...stops import Reason
from ..agent_step import Step
from ..brief import Brief


def abort_unfinished(ticket):
    """Its tidy, right after the agent, before any check: a rebase it left unfinished in the
    ticket's worktree is aborted, so the checks see the branch as it was and the next try
    starts clean."""
    wt = ticket.worktree
    for d in ("rebase-merge", "rebase-apply"):
        if (wt / process.run("git", "rev-parse", "--git-path", d, cwd=wt)).exists():
            process.try_run("git", "rebase", "--abort", cwd=wt)
            return


STEP = Step(run="rebase", name="rebase agent", stops_as=StopKind.REBASE, tidy=abort_unfinished)


def brief(ticket, onto, conflicts):
    """The rebase agent on `ticket` (one ticket's, or the night review's fix) runs its skill on
    the rebase onto `onto` the script started, which stopped on the `conflicts` (file names)."""
    line = (
        f"night-flow started rebasing this branch ({ticket.branch}) onto {onto}; it stopped "
        f"on conflicts in: {', '.join(conflicts) or 'files git did not list'}."
    )
    return Brief("rebase", line=line)


def verify(ticket, before, answer):
    """The facts behind the rebase agent's answer: every commit of the branch at `before` is
    still on it, by subject (#320), or its change is: git drops a commit whose change the night
    branch already made (#484 L12). Whether the branch now sits on the night branch decides
    another try, in the flow's rebase."""
    wt = ticket.worktree
    now = {s for _, s in commits_of(wt, f"{before}..HEAD")}
    dropped = [
        s
        for sha, s in commits_of(wt, f"HEAD..{before}")
        if s not in now and not holds_change(wt, sha)
    ]
    if dropped:
        return Reason(
            STEP.stops_as, f"the {STEP.name} dropped the branch's commits: {'; '.join(dropped)}"
        )
    return None


def commits_of(wt, commits):
    """The `commits` (a git range) in `wt`, oldest first: (sha, subject) each."""
    out = process.run("git", "log", "--reverse", "--format=%H %s", commits, cwd=wt)
    return [(sha, subject) for sha, _, subject in (r.partition(" ") for r in out.splitlines())]
