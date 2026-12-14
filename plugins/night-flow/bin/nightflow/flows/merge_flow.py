"""A branch's flow to merged: rebase it, push it, open its PR, the CI wait, and its CI fix and
rebase tries, for a ticket; its CI wait and CI fix serve the night PR too."""

import collections
import threading

from ..agent import steps
from ..core import NO_CI_WAIT
from ..git.worktrees import head, mark, undo_to
from ..kinds import StopKind
from ..process import Clock
from ..stops import Reason, TicketStop
from ..text import names, who
from . import ci_wait

__all__ = ["MergeFlow", "PrDraft", "already_failing"]

# the PR a branch opens on its first push: its `title` and `body`, and `on_pr(url)` once it is open
PrDraft = collections.namedtuple("PrDraft", "title body on_pr")


def already_failing(checks, default, pr):
    """Why no fix agent runs for `pr`: its red `checks` already failed on the `default` branch
    before the night."""
    one = len(checks) == 1
    return (
        f"{', '.join(checks)} {'was' if one else 'were'} already failing on {default} before "
        f"the night, so {'it is' if one else 'they are'} not this ticket's; no fix agent runs "
        f"for {pr}"
    )


def log_text(logs):
    """The CI fix's log: each red check's failed log under its name."""
    return "\n".join(f"== {name} ==\n{log}" for name, log in logs)


def not_the_tests(logs, tests):
    """The red checks whose failed log (`logs`, (check name, log) pairs) names none of the test
    writer's files in `tests`: something else is red there. A check with no log to read is
    none of them: nothing says what is red in it."""
    files = {f for name in tests for f in (name, name.rsplit("/", 1)[-1])}
    return [c for c, log in logs if log and not any(f in log for f in files)]


def red_too(others):
    """Why no test writer answers a CI fix's test-wrong: the `others` checks are red too."""
    one = len(others) == 1
    return (
        f"but {', '.join(others)} {'is' if one else 'are'} red too, and "
        f"{'its' if one else 'their'} log names no test writer's test, so the test writer's "
        "answer can't turn CI green: "
        "no test writer runs"
    )


class MergeFlow:
    """A ticket's branch from its last commit to its merged PR (its wait and CI fix also take
    the night PR to green): every rebase, push, CI wait, CI fix and rebase try, on the branch's
    own TicketFixes."""

    def __init__(self, parts, of):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.github, self.folder, self.stops = parts.github, parts.folder, parts.stops
        self.agent_runs, self.queue = parts.agent_runs, parts.queue
        self.ticket_branch, self.opener = parts.ticket_branch, parts.opener
        self.of = of  # the night's settings: a NightOf
        self.no_ci_wait = NO_CI_WAIT  # seconds a PR with no check waits before it stops (#262)
        # the tickets inside their merge call: a stop that cuts one short reads its PR (#504)
        self.in_merge, self.in_merge_lock = set(), threading.Lock()

    def run(self, ticket, draft, tests, fixes, answer=None, own=None):
        """Take `ticket`'s branch (a Ticket with no PR yet) to merged: rebase it, push it, open
        its PR (`draft`, a PrDraft) into the night branch, and the CI wait, which merges it once
        its checks pass. Up to maxFixTries CI fix runs while red, a rebase on conflict; a CI
        fix's test-wrong gets the test writer's one answer, and `tests` follow it (#359).
        `fixes`: the ticket's TicketFixes; `answer(ticket, fixes, tests, complaint, start)`
        (`start` a Mark) the test writer's answer to a test-wrong, None for the night fix,
        which has no test writer of its own; `own`: the head commits night-flow already pushed
        (a second try's, #447). Return the PR once merged; a stop raises a TicketStop."""
        own, conflict = list(own or []), False
        while True:
            moved = self.rebase_for(ticket, tests, fixes, conflict)
            reason = self.ticket_branch.foreign_push(ticket.branch, ticket.pr, own)
            if reason:
                raise TicketStop(reason)
            ticket = self.push(ticket, draft, own)
            # after a rebase that moved the branch, GitHub may still say dirty: a poll first
            result = self.wait_parked(ticket, conflict or moved, own)
            if isinstance(result, ci_wait.Merged):
                self.ticket_branch.merged(ticket)
                return ticket.pr
            tests = self.after_wait(ticket, result, tests, fixes, answer)
            # a PR only behind the night branch rebases with no rebase try: another merged (#471)
            conflict = isinstance(result, ci_wait.Conflict) and not result.behind

    def inside_merge(self, n, inside):
        """Ticket `n`'s merge call starts (`inside`) or answered: a stop reads the PR of one
        whose call it cut short (#504)."""
        with self.in_merge_lock:
            (self.in_merge.add if inside else self.in_merge.discard)(n)

    def was_merging(self, n):
        """Whether ticket `n` was inside its merge call when a stop cut it short."""
        with self.in_merge_lock:
            return n in self.in_merge

    def rebase_for(self, ticket, tests, fixes, conflict):
        """Rebase before a push. After a `conflict`, a rebase that went through without its
        agent still takes a rebase try, so a conflict GitHub is slow to clear can't loop
        (#178). Return whether the rebase moved the branch; a stop raises a TicketStop."""
        budget = fixes.budget
        tried, before = budget.used["rebase"], head(ticket.worktree)
        self.rebase(ticket, tests, fixes)
        moved = head(ticket.worktree) != before
        if not conflict or budget.used["rebase"] != tried:
            return moved
        why = budget.take("rebase", agent=False)
        if why:
            raise TicketStop(
                Reason(StopKind.REBASE, f"{ticket.pr} still conflicts with {self.of.base} {why}")
            )
        return moved

    def push(self, ticket, draft, own):
        """Push the branch, keeping its head in `own`, and open its PR the first time; return
        the Ticket with its PR. A head already pushed last (a defended test changed nothing)
        isn't pushed again: the next wait reads it as it stands."""
        if ticket.pr and own and head(ticket.worktree) == own[-1]:
            return ticket
        pushed = self.ticket_branch.push(ticket)
        if pushed:
            own.append(pushed)
            if isinstance(ticket.number, int):  # a second try knows them (#479)
                self.tickets.note(ticket.number, pushed=list(own))
        if ticket.pr is None:
            pr = self.ticket_branch.open_pr(ticket, draft.title, draft.body)
            draft.on_pr(pr)
            ticket = ticket._replace(pr=pr)
            self.say.log(f"{who(ticket.number)} PR {pr}")
        return ticket

    def wait_parked(self, ticket, settle, own, merge=True):
        """The CI wait, with the ticket's machine slot free meanwhile; a fix or a rebase after
        it takes the slot back first. Not `merge`: the night PR's, which ends green."""
        with self.queue.parked_while(ticket.number):
            result = self.wait(ticket, settle, own or None, merge)
        if isinstance(result, (ci_wait.Red, ci_wait.Conflict)):  # a fix or a rebase runs here
            self.queue.take_slot(ticket.number)
        return result

    def after_wait(self, ticket, result, tests, fixes, answer=None):
        """What a CI wait that didn't merge leads to: a CI fix, or a rebase on conflict, then
        another push and wait. Return the test writer's lines `tests` as they stand then; a
        stop raises a TicketStop."""
        if isinstance(result, ci_wait.Stop):
            raise TicketStop(result.reason)
        if isinstance(result, ci_wait.Red):
            known = self.folder.read_failing_checks() or set()
            before = [c["name"] for c in result.failed if c["name"] in known]
            if before:  # red before the night: a fix on the ticket's branch can't turn them green
                raise TicketStop(
                    Reason(StopKind.CI, already_failing(before, self.of.default, ticket.pr))
                )
            why = fixes.budget.take("ci")
            if why:
                raise TicketStop(
                    Reason(StopKind.CI, f"CI still red {why} ({names(result.failed)}): {ticket.pr}")
                )
            return self.fix_ci(ticket, result.failed, tests, fixes, answer)
        # a conflict: each rebase for one is a rebase try, and the next look waits a poll
        if result.behind:  # no conflict, no gap (#471)
            self.say.log(f"#{ticket.number} PR is behind {self.of.base}, rebasing")
            return tests
        self.say.note(
            f"#{ticket.number} PR conflicts with {self.of.base}, rebasing", kind=StopKind.REBASE
        )
        return tests

    def rebase(self, ticket, tests, fixes):
        """Rebase `ticket`'s branch onto the night branch. On a conflict, rebase agents run from
        the ticket's fix budget (maxFixTries rebase tries, twice maxFixTries in all), each checked
        like a fix agent: a changed line of the test writer's stops at once. The script starts
        each rebase and hands its agent the conflicted files (#322). Return once the branch sits
        on the night branch; a stop raises a TicketStop."""
        conflicts = self.ticket_branch.rebase_onto_night(ticket)
        budget, onto = fixes.budget, f"origin/{self.of.base}"
        while conflicts is not None:
            why = budget.take("rebase")
            if why:
                self.ticket_branch.abort_rebase(ticket)
                raise TicketStop(
                    Reason(
                        StopKind.REBASE,
                        f"could not rebase {ticket.branch} onto {self.of.base} {why}",
                    )
                )
            attempt = budget.attempt("rebase")
            self.say.note(
                f"#{ticket.number} rebase conflict, rebase agent try {attempt}",
                kind=StopKind.REBASE,
            )
            trying = f"{attempt}: conflict with {self.of.base}"
            facts = {"onto": onto, "conflicts": conflicts}
            _, problem = self.agent_runs.step(
                steps.rebase, ticket, cfg=fixes.cfg, tests=tests, facts=facts, trying=trying
            )
            if problem:
                raise TicketStop(Reason(problem.kind, f"rebase conflict; {problem}"))
            if self.ticket_branch.on_night_branch(ticket):
                return
            conflicts = self.ticket_branch.rebase_onto_night(ticket)

    def fix_ci(self, ticket, failed, tests, fixes, answer=None):
        """CI is red (after a re-run, if it had one): one CI fix on `ticket`'s branch, on the
        ci try just taken from the budget of its `fixes` (TicketFixes). When it says a test
        writer's test is wrong, the test writer answers (`answer`), once a ticket, and the try
        is given back (#359). Return the test writer's lines `tests` as they stand once there is
        a commit to push; a stop raises a TicketStop."""
        wt, budget = ticket.worktree, fixes.budget
        attempt = budget.attempt("ci")
        start = mark(wt)  # what a test-wrong undoes back to
        logs = self.ticket_branch.failed_logs(failed)
        what = f"CI red ({names(failed)})"
        self.say.note(f"#{ticket.number} {what}, fix try {attempt}", kind=StopKind.CI)
        trying = f"{attempt}: {what}"  # the board: "CI fix agent running (...)"
        facts = {"checks": names(failed), "log": log_text(logs)}
        _, problem = self.agent_runs.step(
            steps.ci_fix, ticket, cfg=fixes.cfg, tests=tests, facts=facts, trying=trying
        )
        if problem is None:
            return tests
        # the night fix has no test writer of its own to answer: no `answer`
        if problem.kind == StopKind.TEST_WRONG and tests and answer:
            others = not_the_tests(logs, tests)
            if others:  # the test writer's answer can't turn those green: it doesn't run
                undo_to(wt, start)
                raise TicketStop(Reason(StopKind.CI, f"{what}; {problem}; {red_too(others)}"))
            budget.give_back("ci")
            return answer(ticket, fixes, tests, problem, start)
        raise TicketStop(Reason(problem.kind, f"{what}; {problem}"))

    def wait(self, ticket, settle=False, own=None, merge=True):
        """The CI wait on `ticket`'s PR (ci_wait.CiWait): its result. `settle`: a poll first;
        `own`: the head commits night-flow pushed; not `merge`: green ends it, unmerged."""
        n, of = ticket.number, self.of
        snapshot = (self.opener.snap or {}).get("bodies", {}).get(str(n))
        pr = ci_wait.WaitPr(ticket.pr, n, snapshot)
        required = of.cfg["requiredChecks"] or []
        gates = ci_wait.Gates(required, self.no_ci_wait, of.methods if merge else None)

        def outside(checks):  # the checks outside the gate, for the report
            if isinstance(n, int):
                self.tickets.note(n, outsideChecks=checks)

        tell = ci_wait.Tell(
            self.say.note,
            self.say.log,
            self.view.doing,
            outside,
            lambda inside: self.inside_merge(n, inside),
        )
        waiter = ci_wait.CiWait(self.github, Clock(), tell, self.stops.stopping)
        return waiter.run(pr, gates, own, settle)
