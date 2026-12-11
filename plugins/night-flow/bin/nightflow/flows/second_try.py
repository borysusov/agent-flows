"""The second try (#447): once the queue ends, each ticket that stopped for an outside reason
(GitHub down) runs once more, from where it stopped."""

from ..core import STOP_LABEL
from ..github.repo_facts import pr_checks
from ..kinds import StopKind
from ..stops import NetworkError

__all__ = ["MERGE", "OPEN_PR", "REDO", "SecondTry", "second_step"]

# where a second try starts: its open PR's CI wait and merge, opening its PR, or from the start
MERGE, OPEN_PR, REDO = "merge", "open-pr", "redo"
SAYS = {
    MERGE: "its PR is open: merging it once CI is green",
    OPEN_PR: "its branch is pushed: opening its PR",
    REDO: "running it again from the start",
}


def second_step(pr, pushed):
    """Where a ticket stopped for an outside reason starts again: MERGE when its open `pr`
    (its branch's open PR, or None) has no red check, OPEN_PR when its branch is `pushed` with
    no PR, else REDO."""
    if pr:
        red = any(c["bucket"] in ("fail", "cancel") for c in pr_checks(pr["statusCheckRollup"]))
        return REDO if red else MERGE
    return OPEN_PR if pushed else REDO


class SecondTry:
    """The tickets the night stopped for an outside reason, each tried once more after the
    queue: never one stopped for its own reasons (blocked, tests changed, findings, ...). Each
    goes back to the queue, so they run side by side under the night's cap and lanes (#463)."""

    def __init__(self, parts, ticket_flow):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.tickets = parts.say, parts.tickets
        self.github, self.queue, self.cleanup = parts.github, parts.queue, parts.cleanup
        self.ticket_branch = parts.ticket_branch
        self.ticket_flow = ticket_flow  # a TicketFlow: finish() takes a ticket on to merged

    def run(self):
        """Give each ticket stopped as GitHub down its second try, once a night: one whose
        work is done goes back to the queue to go on from its PR; any other is undone for the
        queue to run again. Return whether the queue has work again."""
        tried = self.tickets.night.get("secondTry", [])
        due = [
            (k, r)
            for k, r in self.tickets.stopped_items()
            # work Ctrl+C already kept has no worktree: the next night picks it up (#480)
            if r.get("kind") == StopKind.GITHUB_DOWN and k not in tried and not r.get("kept")
        ]
        if not due:
            return False
        self.tickets.note_night(secondTry=sorted({*tried, *(k for k, _ in due)}, key=int))
        again = False
        for k, r in due:
            again = self.try_again(int(k), r) or again
        return again

    def try_again(self, n, record):
        """Ticket `n`'s second try, from its `record`. Return whether the queue runs it: from
        its PR, or undone, from the start. A ticket GitHub still doesn't answer for stays
        stopped as GitHub down: the night's end keeps its work."""
        branch = record.get("branch")
        try:
            pr = self.ticket_branch.open_pr_of(branch) if branch else None
            step = second_step(pr, bool(branch) and self.ticket_branch.pushed(branch))
        except NetworkError as e:  # still down: the night's end keeps its work (#448)
            self.say.log(f"#{n} stopped as GitHub down: no second try, GitHub still down: {e}")
            return False
        self.say.log(f"#{n} stopped as GitHub down: second try, {SAYS[step]}")
        if step == REDO:
            self.unlabel(n)
            if self.cleanup.undo(str(n), record):
                self.say.log(f"#{n} its PR merged meanwhile")
                return False
            self.tickets.forget(n)
            return True
        url = pr["url"] if pr else None

        def go_on(issue):  # on its queue thread: one the queue never starts keeps its label
            self.unlabel(n)
            self.ticket_flow.finish(n, record, url, issue.labels)

        self.queue.add(n, go_on)
        return True

    def unlabel(self, n):
        """Ticket `n` runs again: the stop label leaves its issue."""
        self.github.try_gh("issue", "edit", str(n), "--remove-label", STOP_LABEL)
