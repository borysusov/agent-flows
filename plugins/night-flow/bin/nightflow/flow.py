"""The flow: the night as a story, and every decision between its steps."""

import collections
import datetime
import os
import re

from . import ci_wait, process, steps, worktrees
from .agent_step import Ticket, guard_read
from .core import NIGHT_START_REFS, NO_CI_WAIT, handoff, night_start_tag
from .findings import fixed, located
from .git_reads import changed_files
from .issues import all_by_hand, merged_comment, signed
from .kinds import StopKind
from .process import Clock, ran_over
from .protected_lines import added_lines, after_fix, merge_protected
from .report import findings_md, fix_body, numbered, proved
from .settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from .stale_docs import stale_docs
from .stops import NightStop, Reason, TicketStop, stop_of
from .text import cut, names, who
from .tickets import BY_YOU
from .view import TAGS
from .worktrees import (
    copy_env_files,
    exclude_worktree_extras,
    head,
    open_worktree,
)

__all__ = ["Built", "FixBudget", "Flow", "FlowParts", "night_runs", "ticket_runs"]

# what a ticket's build leaves: its agent's `answer`, why the ticket is only partly done or ""
# (`partial`), the test writer's lines as they stand (`tests`) and the commit its last run
# started from (`start`)
Built = collections.namedtuple("Built", "answer partial tests start")

# the parts a night's flow is given: its lines (`say`), its `view`, its tickets' records
# (`tickets`), `github`, its `folder`, its `stops`, its `agent_runs`, the `queue`, the
# `ticket_branch`, the ticket `files`, the `cleanup`, the `opener` (NightOpen) and the `end_report`
FlowParts = collections.namedtuple(
    "FlowParts",
    "say view tickets github folder stops agent_runs queue ticket_branch files cleanup opener end_report",
)


def night_runs(tries):
    """The most agent runs the night's own steps take with maxFixTries `tries`, once a night:
    its review and its fix, then taking the fix to merged, with a FixBudget of its own like a ticket's:
    twice `tries` CI fix or rebase runs (#295). Return (the count, the words for them)."""
    if not tries:
        return 2, "the night's review and its fix"
    return 2 + 2 * tries, f"the night's review, its fix and {2 * tries} CI fix or rebase runs"


def ticket_runs(tries):
    """The most agent runs one ticket takes with maxFixTries `tries`, and what they are: its
    test writer, build and review, and on a test-wrong the test writer's one answer and a
    second build (#373; after a CI fix's test-wrong, no second build runs: #359); with fix
    tries, one review fix and its re-review, then the FixBudget's CI fix and rebase runs,
    twice `tries` in all (#295)."""
    runs = [
        "test writer",
        "build",
        "review",
        "on a test-wrong the test writer's answer and a rebuild",
    ]
    if tries:
        runs += ["review fix", "its re-review", f"{2 * tries} CI fix or rebase runs"]
    return 7 + 2 * tries if tries else 5, runs


class FixBudget:
    """One ticket's fix tries: `per` for each problem (ci, rebase: maxFixTries), and `total`
    fix-agent runs in all (twice maxFixTries). A clean rebase for a conflict counts against the
    rebase tries, not the total: no agent ran. The ticket review's one fix try is outside it."""

    def __init__(self, per, total):
        self.per, self.total = per, total
        self.used = collections.Counter()
        self.agents = 0

    def take(self, problem, agent=True):
        """Use one try for `problem`. Return None, or why not: the limit it hit, for a reason."""
        if self.used[problem] >= self.per:
            return f"after {self.per} {'tries' if problem == 'rebase' else 'fix tries'}"
        if agent and self.agents >= self.total:
            return f"after the ticket's {self.total} fix runs (twice maxFixTries)"
        self.used[problem] += 1
        self.agents += agent
        return None

    def give_back(self, problem):
        """Give back the try just taken for `problem`: its agent changed nothing, so the
        problem is still untried. Its run still counts against the total."""
        self.used[problem] -= 1

    def attempt(self, problem):
        """The try just taken, for the board: "1/2"."""
        return f"{self.used[problem]}/{self.per}"


class Flow:
    """The night as a story: open it; take each ticket from its issue to its merged PR; then
    the night's review and its fix, the cleanup and the report. Every decision (stop, one fix
    try, re-run, merge) is made here. Steps and parts only report what they found."""

    def __init__(self, parts, of):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.github, self.folder, self.stops = parts.github, parts.folder, parts.stops
        self.agent_runs, self.queue, self.files = parts.agent_runs, parts.queue, parts.files
        self.ticket_branch, self.cleanup = parts.ticket_branch, parts.cleanup
        self.opener, self.end_report = parts.opener, parts.end_report
        self.of = of  # the night's settings: a NightOf
        self.no_ci_wait = NO_CI_WAIT  # seconds a PR with no check waits before it stops (#262)
        self.budgets = {}  # worktree -> its FixBudget
        self.cfgs = {}  # worktree -> its ticket's settings, for the test writer's answer to CI
        # worktree -> the first test-wrong and the test writer's answer to it: one per ticket
        self.test_answers = {}

    # -- the night -------------------------------------------------------------
    def run(self):
        """The whole night: open it, run its queue, end it. Return the exit code."""
        snap = self.open_night()
        self.queue.run_queue(snap, self.ticket)
        return self.end()

    def open_night(self):
        """Before the first ticket: the preflight, the night branch and its queue, and what an
        earlier start of this night left behind. Return the queue as the night started."""
        # the pid first: it tells a second `start` this night runs, from its preflight on, and
        # a later report whether a ticket still `running` lost its night
        self.tickets.note_night(pid=os.getpid(), repo=self.of.repo)
        self.opener.preflight()
        snap = self.opener.open()
        self.opener.protection()
        self.agent_runs.clear_tmp()
        self.cleanup.retry_cut_off()
        self.opener.known_failures()
        self.say.log(
            f"queue: {snap['tickets']}, cap {self.of.cap}, model {self.of.cfg['model']}",
            not self.view.live,
        )
        return snap

    def end(self, review=True):
        """The night's end: its review and fix if any ticket merged, the cleanup, then the
        report. Return the exit code."""
        if review and self.tickets.numbers("merged"):
            self.night_review()
        self.cleanup.clean_stopped()
        self.cleanup.clear_worktrees()
        self.cleanup.clear_labels(self.opener.snap)
        self.cleanup.person_commits()
        self.agent_runs.clear_tmp()
        self.end_report.branch_state(self.tickets)
        return self.end_report.write(self.tickets, self.stops)

    # -- one ticket --------------------------------------------------------------
    def ticket(self, issue):
        """One ticket, on its own thread: open it, the test writer (unless the ticket's tests
        are off), the build, the ticket review and one fix try, then take it to merged and close its
        issue. A problem anywhere raises a TicketStop, a failed setup a NightStop: the queue
        records the stop."""
        ticket, cfg, setup = self.open_ticket(issue)
        n, wt, files = ticket.number, ticket.worktree, self.files

        def on_pr(pr):
            self.tickets.note(n, pr=pr)

        problem = files.write_ticket(n, wt, self.opener.snap)
        if problem:
            raise TicketStop(problem)
        problem = self.run_setup(wt)
        if problem:  # a failed setup stops the night
            raise NightStop(Reason(problem.kind, f"#{n} {problem}"))
        start = head(wt)
        tests = self.acceptance_tests(ticket, cfg, setup, start)
        built = self.build(ticket, cfg, tests)
        tests = built.tests
        files.changed_tests(n, wt, built.start, tests, start)  # for the ticket review
        problem, partial = self.review(ticket, tests, built.partial)
        if problem:
            raise TicketStop(problem)
        changed = files.changed_tests(n, wt, built.start, tests, start)
        body = files.pr_body(n, wt, built.answer["message"], changed, partial)
        pr, reason = self.to_merged(ticket, f"{issue.title} (#{n})", body, tests, on_pr)
        if reason:
            raise TicketStop(reason)
        self.close(n, pr, partial)

    def open_ticket(self, issue):
        """Record the ticket as started, assign it, open its worktree on a new branch from the
        night branch. Return (its Ticket, its settings, its setup)."""
        n = issue.number
        slug = re.sub(r"[^a-z0-9]+", "-", issue.title.lower()).strip("-")[:40]
        wt, branch = self.folder.worktree(n), f"ticket/{n}-{slug}"
        ticket = Ticket(n, wt, branch, None, f"origin/{self.of.base}")
        cfg = ticket_cfg(self.of.cfg, issue.labels)
        setup = ticket_setup(cfg, issue.labels)
        self.cfgs[wt] = cfg
        # recorded before it's assigned: a crash in between leaves a trace a resumed night clears
        self.tickets.start(n, title=issue.title, branch=ticket.branch, setup=setup)
        self.view.doing("setting up its worktree")
        self.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        process.run("git", "fetch", "origin", self.of.base)
        base = f"origin/{self.of.base}"
        open_worktree(ticket.worktree, self.folder.worktrees, "-B", ticket.branch, base)
        unknown = unknown_labels(issue.labels)
        if unknown:
            self.say.note(
                f"#{n} ignoring unknown label(s): {', '.join(unknown)}",
                warn=True,
                kind=StopKind.CONFIG,
            )
        with self.view.lock:
            self.view.tags[n] = [TAGS[x] for x in issue.labels if x in TAGS]
        self.say.log(f"#{n} {setup_text(setup)}")
        return ticket, cfg, setup

    def run_setup(self, wt):
        """Copy the git-ignored .env* files into a new worktree and run the config's `setup`
        there; return why it failed, or None. One that runs over stops this ticket only."""
        copy_env_files(worktrees.repo_top(), wt)
        if not self.of.cfg["setup"]:
            return None
        self.view.doing("running setup")
        setup = self.of.cfg["setup"]
        code, output = process.run_command(
            setup, wt, self.agent_runs.env(wt, setup=True), stopping=self.stops.stopping
        )
        if code is None:  # it may hang on this ticket only: the night goes on (#223)
            raise TicketStop(Reason(StopKind.SETUP, f"setup `{setup}` {ran_over()}"))
        if not code:
            return None
        return Reason(StopKind.SETUP, f"setup failed: {output[-1000:]}")

    def acceptance_tests(self, ticket, cfg, setup, start):
        """The ticket's acceptance tests, before any code (HEAD at `start`): the test writer's,
        unless the ticket's tests are off, or the ticket file marks every criterion by hand
        and the script skips it (#321). Return the lines no later agent may change."""
        if not setup["tests"]:
            return self.no_tests(ticket.worktree)
        if all_by_hand((ticket.worktree / handoff("ticket")).read_text()):
            self.say.log(
                f"#{ticket.number} test writer skipped: every acceptance criterion is by hand"
            )
            return self.by_hand(ticket)
        return self.test_writer(ticket, cfg, start)

    def test_writer(self, ticket, cfg, start):
        """The test writer commits failing acceptance tests from the ticket alone, before any
        code (HEAD at `start`). Return its own lines, which no later agent may change (#101)."""
        n, wt = ticket.number, ticket.worktree
        _, problem = self.agent_runs.step(steps.test_writer, ticket, cfg=cfg)
        if problem:  # a no-tests answer is one: its verify never believes it
            raise TicketStop(problem)
        files, tests = guard_read(lambda: (changed_files(wt, start), added_lines(wt, start)))
        return self.guard(n, wt, files, tests)

    def guard(self, n, wt, files, tests):
        """The test writer's lines `tests` in its `files`, which no later agent may change: kept
        for the report and handed to the later agents. Return them."""
        self.tickets.note(n, tests=files, protected=tests)
        self.files.protected_tests(wt, tests)
        return tests

    def by_hand(self, ticket):
        """Every acceptance criterion is by hand, and the script ran no test writer: no tests
        to guard, and the build still runs, as with tests off."""
        n = ticket.number
        self.say.note(f"#{n} no automated tests: criteria are by hand")
        self.tickets.note(n, noTests=True)
        (ticket.worktree / handoff("no-test-writer")).write_text(
            "No test writer ran: every acceptance criterion is by hand, so no test can check "
            "it. Write no acceptance tests.\n"
        )
        return {}

    def no_tests(self, wt):
        """Tests off: the build writes the acceptance tests itself, so none are guarded."""
        (wt / handoff("no-test-writer")).write_text(
            "No test writer ran for this ticket: write its acceptance tests yourself first.\n"
        )
        return {}

    def build(self, ticket, cfg, tests):
        """The build makes the tests pass, and may not touch the test writer's lines `tests`.
        When it says a test writer's test is wrong, the test writer answers once and the build
        runs again (#373). Return what it leaves: a Built."""
        while True:
            start = head(ticket.worktree)
            answer, problem = self.agent_runs.step(steps.build, ticket, cfg=cfg, tests=tests)
            if problem is None:
                break
            if problem.kind != StopKind.TEST_WRONG or not tests:  # no test writer's to answer
                raise TicketStop(problem)
            tests = self.answer_test_wrong(ticket, cfg, tests, problem, start)
        partial = (answer.get("partial") or "").strip()
        if partial:
            self.tickets.note(ticket.number, partial=partial)
        return Built(answer, partial, tests, start)

    def answer_test_wrong(self, ticket, cfg, tests, complaint, start):
        """An agent that started at commit `start` says a test writer's test is wrong
        (`complaint`, a test-wrong Reason): a test-wrong changes nothing, so what the agent did
        is undone; then the test writer fixes or defends the test, once a ticket, and its answer
        goes to the agents after it. A second complaint stops the ticket, naming both and the
        answer. Return the test writer's lines `tests` as they stand after its answer, guarded
        anew."""
        n, wt = ticket.number, ticket.worktree
        process.run("git", "reset", "-q", "--hard", start, cwd=wt)
        # its new files too; the ignored ones stay (.night-flow/, .env*, dependencies)
        process.run("git", "clean", "-q", "-d", "--force", cwd=wt)
        answered = self.test_answers.get(wt)  # the first complaint and its answer, as one text
        if answered:
            raise TicketStop(
                Reason(
                    StopKind.TEST_WRONG, f"{complaint}, after the test writer's answer: {answered}"
                )
            )
        self.say.note(f"#{n} {cut(str(complaint), 100)}; the test writer answers it once")
        before = head(wt)
        facts = {"complaint": str(complaint)}
        answer, problem = self.agent_runs.step(steps.test_answer, ticket, cfg=cfg, facts=facts)
        if problem:
            raise TicketStop(Reason(problem.kind, f"{complaint}; then {problem}"))
        said = "fixed its test" if answer["status"] == "done" else "says its test is right"
        reply = f"the test writer {said}: {answer['message']}"
        self.test_answers[wt] = f"{complaint}; {reply}"
        (wt / handoff("test-answer")).write_text(f"{complaint}\n\n{reply[0].upper()}{reply[1:]}\n")
        files, tests = guard_read(lambda: (changed_files(wt, before), after_fix(wt, before, tests)))
        files = list(dict.fromkeys(self.tickets.get(n).get("tests", []) + files))
        return self.guard(n, wt, files, tests)

    def review(self, ticket, tests, partial=""):
        """A fresh ticket review reads only this ticket's change, and answers the build's
        `partial` claim, if any. Its findings get one fix try (none with maxFixTries 0), then a
        second review of those findings. Return (a reason to stop the ticket: the findings that
        still stand, or None to take it to merged; why the ticket is partly done, as the script keeps it)."""
        n, wt = ticket.number, ticket.worktree
        claim = wt / handoff("partial")
        if partial:
            claim.write_text(f"The implementer says the ticket is only partly done: {partial}\n")
        answer = self.reviewed(ticket)
        claim.unlink(missing_ok=True)  # the second look checks the findings only
        partial = self.kept_partial(n, partial, answer)
        found = answer["findings"]
        self.tickets.note(n, review=found)
        if not found:
            return None, partial
        findings = self.located(wt, found, f"#{n} ticket review")  # the fix's input only
        if self.of.cfg["maxFixTries"] == 0:
            return Reason(
                StopKind.REVIEW,
                f"the ticket review found (no fix tries with maxFixTries 0): {numbered(found)}",
            ), partial
        return self.fix_findings_once(ticket, tests, found, findings), partial

    def kept_partial(self, n, partial, answer):
        """The build's `partial` claim as the ticket review's `answer` leaves it (#320)."""
        kept = steps.ticket_review.partial(partial, answer)
        if partial and not kept:
            self.tickets.note(n, partial="")
            self.say.log(
                f"#{n} ticket review: the change does the whole ticket, not partial ({partial})",
                kind=StopKind.CLAIM,
            )
        return kept

    def fix_findings_once(self, ticket, tests, found, findings):
        """One fix try of `findings`, the review's findings that point at real lines, then a
        second review of all it `found`: a dropped one is only left out of the fix's input
        (#320). Return a reason to stop the ticket (the findings that still stand), or None to
        take it to merged."""
        n, wt = ticket.number, ticket.worktree
        if not findings:  # nothing a fix could find: they stand as the review said them
            return Reason(
                StopKind.REVIEW,
                f"the ticket review found (none points at a real line, so no fix ran): "
                f"{numbered(found)}",
            )
        (wt / handoff("review-findings")).write_text(findings_md(f"#{n}", findings))
        self.say.note(
            f"#{n} ticket review: {len(findings)} findings, one fix try; worst: "
            f"{cut(findings[0], 100)}"
        )
        what = "ticket review findings"
        # the board shows "review fix agent running (<what>)"
        _, reason = self.agent_runs.step(steps.review_fix, ticket, tests=tests, trying=what)
        if reason:
            return Reason(reason.kind, f"{what}; {reason}. The review found: {numbered(found)}")
        # the second look checks every finding, the ones the fix never read too
        (wt / handoff("review-findings")).write_text(findings_md(f"#{n}", found))
        still = self.reviewed(ticket)["findings"]
        # kept: a later fix agent (CI, rebase) reads them as context for its own problem
        self.tickets.note(n, reviewAfterFix=still)
        if still:
            return Reason(
                StopKind.REVIEW,
                f"the ticket review's findings still stand after a fix try: {numbered(still)}",
            )
        return None

    def located(self, wt, findings, lead):
        """The `findings` whose every `file:line` is a real line in `wt`: only those go to a fix.
        Each other one is logged, led by `lead` (#320)."""
        kept, dropped = located(wt, findings)
        for pointer, f in dropped:
            self.say.log(
                f"{lead} finding dropped, {pointer} is no line here: {f}", kind=StopKind.CLAIM
            )
        return kept

    def reviewed(self, ticket):
        """One ticket review of this ticket's diff; return its answer. With
        handoff("review-findings") in the worktree, it checks only whether those still stand."""
        wt = ticket.worktree
        diff = process.run("git", "diff", f"origin/{self.of.base}...HEAD", cwd=wt)
        (wt / handoff("diff")).write_text(diff + "\n")
        stale, found = wt / handoff("stale-docs"), stale_docs(wt, diff)
        if found:
            stale.write_text(found)
        elif stale.exists():
            stale.unlink()
        answer, problem = self.agent_runs.step(steps.ticket_review, ticket)
        if problem:
            raise TicketStop(problem)
        return answer

    def close(self, n, pr, partial):
        """Ticket `n`'s PR merged: record it, log it, and close its issue (a partial one's
        stays open, with why)."""
        if not self.tickets.merged(n):  # Ctrl+C stopped it first: a resumed night closes it
            self.say.log(f"#{n} merged into {self.of.base}, but it stays {BY_YOU}")
            return
        self.resolve_follow_ups(n)
        comment = signed(merged_comment(self.of.base, pr, partial))
        if partial:  # its issue stays open, with why (#251)
            self.github.gh("issue", "comment", str(n), "--body", comment, safe_to_repeat=False)
            self.say.log(f"#{n} merged; partial, so its issue stays open")
            return
        self.github.gh("issue", "close", str(n), "--comment", comment, safe_to_repeat=False)
        self.say.events.merged(n)

    def resolve_follow_ups(self, n):
        """Ticket `n`'s PR merged ("night": the night fix's): the follow-ups its runs resolved
        count now (#320)."""
        with self.tickets.lock:
            self.folder.resolve_follow_ups(n)

    # -- a branch to merged: push, the CI wait, fixes ------------------------------
    def to_merged(self, ticket, title, body, tests, on_pr):
        """Take `ticket`'s branch (a Ticket with no PR yet) to merged: rebase it, push it, open
        its PR into the night branch, and the CI wait, which merges it once its checks pass.
        Up to maxFixTries CI fix runs while red, a rebase on conflict; a CI fix's test-wrong
        gets the test writer's one answer, and `tests` follow it (#359). Return (pr, None) once
        merged, else (pr, reason)."""
        budget, own, conflict = self.budget(ticket.worktree), [], False
        while True:
            reason = self.rebase_for(ticket, tests, budget, conflict)
            reason = reason or self.ticket_branch.foreign_push(ticket.branch, ticket.pr, own)
            if reason:
                return ticket.pr, reason
            ticket = self.push(ticket, title, body, own, on_pr)
            result = self.ci_wait(ticket, conflict, own)
            if isinstance(result, ci_wait.Merged):
                self.ticket_branch.merged(ticket)
                return ticket.pr, None
            reason, tests = self.after_wait(ticket, result, tests, budget)
            if reason:
                return ticket.pr, reason
            conflict = isinstance(result, ci_wait.Conflict)

    def budget(self, wt):
        """The worktree's FixBudget: maxFixTries per problem, twice that in all."""
        if wt not in self.budgets:
            tries = self.of.cfg["maxFixTries"]
            self.budgets[wt] = FixBudget(tries, 2 * tries)
        return self.budgets[wt]

    def rebase_for(self, ticket, tests, budget, conflict):
        """Rebase before a push. After a `conflict`, a rebase that went through without its
        agent still takes a rebase try, so a conflict GitHub is slow to clear can't loop
        (#178). Return a reason to stop, or None."""
        tried = budget.used["rebase"]
        reason = self.rebase(ticket, tests)
        if reason or not conflict or budget.used["rebase"] != tried:
            return reason
        why = budget.take("rebase", agent=False)
        if why:
            return Reason(StopKind.REBASE, f"{ticket.pr} still conflicts with {self.of.base} {why}")
        return None

    def push(self, ticket, title, body, own, on_pr):
        """Push the branch, keeping its head in `own`, and open its PR the first time; return
        the Ticket with its PR."""
        pushed = self.ticket_branch.push(ticket)
        if pushed:
            own.append(pushed)
        if ticket.pr is None:
            pr = self.ticket_branch.open_pr(ticket, title, body)
            on_pr(pr)
            ticket = ticket._replace(pr=pr)
            self.say.log(f"{who(ticket.number)} PR {pr}")
        return ticket

    def ci_wait(self, ticket, settle, own):
        """The CI wait, with the ticket's machine slot free meanwhile; a fix or a rebase after
        it takes the slot back first."""
        with self.queue.parked_while(ticket.number):
            result = self.wait(ticket, settle, own or None)
        if isinstance(result, (ci_wait.Red, ci_wait.Conflict)):  # a fix or a rebase runs here
            self.queue.take_slot(ticket.number)
        return result

    def after_wait(self, ticket, result, tests, budget):
        """What a CI wait that didn't merge leads to: (a stop's reason, or None to push and wait
        again after a CI fix or for a rebase on conflict; the test writer's lines `tests` as
        they stand then)."""
        if isinstance(result, ci_wait.Stop):
            return result.reason, tests
        if isinstance(result, ci_wait.Red):
            known = self.folder.read_failing_checks() or set()
            before = [c["name"] for c in result.failed if c["name"] in known]
            if before:  # red before the night: a fix on the ticket's branch can't turn them green
                were = "was" if len(before) == 1 else "were"
                return Reason(
                    StopKind.CI,
                    f"{', '.join(before)} {were} already failing on {self.of.default} before the "
                    f"night, so {'it is' if len(before) == 1 else 'they are'} not this "
                    f"ticket's; no fix agent runs for {ticket.pr}",
                ), tests
            why = budget.take("ci")
            if why:
                return Reason(
                    StopKind.CI, f"CI still red {why} ({names(result.failed)}): {ticket.pr}"
                ), tests
            return self.fix_ci(ticket, result.failed, tests, budget)
        # a conflict: each rebase for one is a rebase try, and the next look waits a poll
        self.say.note(
            f"#{ticket.number} PR conflicts with {self.of.base}, rebasing", kind=StopKind.REBASE
        )
        return None, tests

    def rebase(self, ticket, tests):
        """Rebase `ticket`'s branch onto the night branch. On a conflict, rebase agents run from
        the ticket's fix budget (maxFixTries rebase tries, twice maxFixTries in all), each checked
        like a fix agent: a changed line of the test writer's stops at once. The script starts
        each rebase and hands its agent the conflicted files (#322). Return a reason to stop the
        ticket, or None once the branch sits on the night branch."""
        conflicts = self.ticket_branch.rebase_onto_night(ticket)
        budget, onto = self.budget(ticket.worktree), f"origin/{self.of.base}"
        while conflicts is not None:
            why = budget.take("rebase")
            if why:
                self.ticket_branch.abort_rebase(ticket)
                return Reason(
                    StopKind.REBASE, f"could not rebase {ticket.branch} onto {self.of.base} {why}"
                )
            attempt = budget.attempt("rebase")
            self.say.note(
                f"#{ticket.number} rebase conflict, rebase agent try {attempt}",
                kind=StopKind.REBASE,
            )
            trying = f"{attempt}: conflict with {self.of.base}"
            facts = {"onto": onto, "conflicts": conflicts}
            _, problem = self.agent_runs.step(
                steps.rebase, ticket, tests=tests, facts=facts, trying=trying
            )
            if problem:
                return Reason(problem.kind, f"rebase conflict; {problem}")
            if self.ticket_branch.on_night_branch(ticket):
                return None
            conflicts = self.ticket_branch.rebase_onto_night(ticket)
        return None

    def fix_ci(self, ticket, failed, tests, budget):
        """CI is red (after a re-run, if it had one): one CI fix on `ticket`'s branch, on the
        ci try just taken from its `budget`. When it says a test writer's test is wrong, the
        test writer answers, once a ticket, and the try is given back (#359). Return (a reason
        to stop the ticket, or None when there is a commit to push; the test writer's lines
        `tests` as they stand then)."""
        wt, attempt = ticket.worktree, budget.attempt("ci")
        start = head(wt)
        log = self.ticket_branch.failed_logs(failed)
        what = f"CI red ({names(failed)})"
        self.say.note(f"#{ticket.number} {what}, fix try {attempt}", kind=StopKind.CI)
        trying = f"{attempt}: {what}"  # the board: "ci fix agent running (...)"
        facts = {"checks": names(failed), "log": log}
        _, problem = self.agent_runs.step(
            steps.ci_fix, ticket, tests=tests, facts=facts, trying=trying
        )
        if problem is None:
            return None, tests
        # the night fix has no test writer of its own to answer
        if problem.kind == StopKind.TEST_WRONG and tests and isinstance(ticket.number, int):
            budget.give_back("ci")
            return None, self.answer_test_wrong(ticket, self.cfgs[wt], tests, problem, start)
        return Reason(problem.kind, f"{what}; {problem}"), tests

    def wait(self, ticket, settle=False, own=None):
        """The CI wait on `ticket`'s PR (ci_wait.CiWait): its result. `settle`: a poll first;
        `own`: the head commits night-flow pushed."""
        n, of = ticket.number, self.of
        snapshot = (self.opener.snap or {}).get("bodies", {}).get(str(n))
        pr = ci_wait.WaitPr(ticket.pr, n, snapshot)
        required = of.cfg["requiredChecks"] or []
        gates = ci_wait.Gates(required, self.no_ci_wait, of.methods)

        def outside(checks):  # the checks outside the gate, for the report
            if isinstance(n, int):
                self.tickets.note(n, outsideChecks=checks)

        tell = ci_wait.Tell(self.say.note, self.say.log, self.view.doing, outside)
        waiter = ci_wait.CiWait(self.github, Clock(), tell, self.stops.stopping)
        return waiter.run(pr, gates, own, settle)

    # -- the night's review and its fix ----------------------------------------------
    def night_review(self):
        """Review the whole night branch while the owner sleeps, then fix what it found; the
        report shows both in the morning. Neither stopping loses the night's report."""
        with self.view.owner("night"):
            self.agent_runs.open_tmp("night")
            wt, note = None, ""
            try:
                wt, setup_error = self.open_review()
                if setup_error:
                    self.say.log(
                        f"review: {setup_error}; reviewing by reading only",
                        kind=StopKind.REVIEW_RUN,
                    )
                    (wt / handoff("setup-failed")).write_text(setup_error + "\n")
                    note = f"The review read the code without running the tests: {setup_error}\n\n"
                self.say.events.reviewing(self.of.base, len(self.tickets.numbers("merged")))
                self.night_start(wt)
                findings = self.located(wt, self.review_night(wt, note), "night review")
                if findings:
                    self.fix_review(wt, findings, setup_error)
            except (
                TicketStop,
                NightStop,
            ) as e:  # the cap, a usage limit that resets too late, a setup that ran over
                self.review_stop(e, note)
            except RuntimeError as e:  # a failed review must not lose the night's report
                self.say.log(f"review failed: {e}", kind=StopKind.REVIEW_RUN)
            finally:
                if wt:
                    worktrees.close_worktree(wt, self.folder.worktrees)
                self.agent_runs.close_tmp("night")

    def open_review(self):
        """The night review's worktree, with its handoff files and `setup` run: the review runs
        the fast checks (lint, types, unit tests), so it needs the dependencies. Return (the
        worktree, why setup failed or None). A setup that runs over raises a TicketStop."""
        self.view.doing("setting up the review")
        wt = self.open_night_worktree()
        self.files.night_review(wt, self.tickets.numbers("merged"))
        return wt, self.run_setup(wt)

    def review_stop(self, e, note):
        """The night's review stopped on `e`: its review.md, led by `note`, says why."""
        reason = self.night_stop_of(e)
        self.folder.review_stopped(note, reason)
        if reason == BY_YOU:  # untagged, as the night's own "Stopped by you": a kind is a gap
            self.say.log(f"review {BY_YOU}")
        else:
            self.say.log(f"review stopped: {reason}", kind=StopKind.REVIEW_RUN)

    def night_stop_of(self, e):
        """The Reason the night's review or its fix stops on `e`; a NightStop stops the night
        too. While Ctrl+C stops the night, `e` is its echo: the owner's stop, BY_YOU."""
        reason = stop_of(e, self.stops.stopping())
        if reason is None:
            return Reason(StopKind.STOP, BY_YOU)
        if isinstance(e, NightStop):
            self.stops.stop_night(reason)
        return reason

    def open_night_worktree(self):
        """The night review's worktree: the night branch, detached. Return it."""
        process.run(
            "git",
            "fetch",
            "origin",
            NIGHT_START_REFS,
            self.of.base,
        )
        exclude_worktree_extras()  # `review` on a clone where `start` never ran
        wt = self.folder.worktree("review")
        open_worktree(wt, self.folder.worktrees, "--detach", f"origin/{self.of.base}")
        return wt

    def night_start(self, wt):
        """The night start tag, where the review first needs it: the start of the diff it reads.
        Missing, the review stops before its agent (#322)."""
        tag = night_start_tag(self.of.date)
        try:
            process.run("git", "rev-parse", "--verify", f"{tag}^{{commit}}", cwd=wt)
        except RuntimeError:
            raise TicketStop(
                Reason(
                    StopKind.REVIEW_RUN,
                    f"tag {tag} is missing: the review has no start to diff from",
                )
            ) from None

    def review_night(self, wt, note):
        """The night review on the night branch, detached in `wt`: its review.md written,
        led by `note`. Return its findings that hold."""
        ticket = Ticket("night", wt, None, None)
        facts = {"date": self.of.date}
        answer, problem = self.agent_runs.step(steps.night_review, ticket, facts=facts)
        findings, covered = proved(answer) if problem is None else ([], "")
        if problem is None:
            self.folder.write_review(note + answer["message"] + covered)
        else:
            self.folder.review_stopped(note, problem)
            self.say.log(f"review stopped: {problem}", kind=StopKind.REVIEW_RUN)
        self.folder.drop_fix()  # a re-run's findings replace the last ones
        return findings

    def fix_review(self, wt, findings, setup_error=None):
        """One night fix of what it safely can of the review's findings, on a branch from the
        night branch, taken to merged like a ticket's. fix.json says which findings were fixed and which
        are left. The review already ran `setup` in `wt`; if it failed (`setup_error`), the fix
        stops before it starts."""
        fix = {"findings": findings, "status": "running", "left": {}}

        def save(**fields):
            fix.update(fields)
            self.folder.write_fix(fix)

        save()
        try:
            reason = setup_error or self.fix_findings(wt, findings, save)
        except Exception as e:  # a failed fix must not lose the night's report
            # e.g. the fix agent hit maxBudgetUsd: only the fix stops
            reason = self.night_stop_of(e)
        if reason == BY_YOU:  # untagged, no kind: Ctrl+C is the owner's, not a gap
            save(status="stopped", reason=BY_YOU)
            self.say.log(f"review fix {BY_YOU}")
        elif reason:
            save(status="stopped", reason=reason, kind=reason.kind)
            self.say.log(f"REVIEW FIX STOPPED: {reason}")
        else:
            save(status="merged")
            self.resolve_follow_ups("night")
            self.say.events.fix_merged()

    def fix_findings(self, wt, findings, save):
        """The night fix on a new branch in `wt`, then taken to merged. Return a reason the fix
        stopped, or None once its PR merged."""
        branch = f"review-fix/{self.of.date}-{datetime.datetime.now():%H%M%S}"
        # the night review's tidy already undid what its test run rewrote
        process.run("git", "switch", "-C", branch, cwd=wt)
        tests = merge_protected(*(v.get("protected") for _, v in self.tickets.items()))
        before = head(wt)
        self.say.events.fixing(len(findings), branch)
        if tests:
            self.files.protected_tests(wt, tests)
        facts = {"date": self.of.date, "base": self.of.base, "findings": findings}
        ticket = Ticket("night", wt, branch, None, night_start_tag(self.of.date))
        answer, problem = self.agent_runs.step(steps.night_fix, ticket, tests=tests, facts=facts)
        if answer.get("status") == "done":
            save(left={str(x["finding"]): x["why"] for x in answer["left"]})
        if problem:
            return problem
        # "fixed" only where the script sees a change for the finding (#136)
        checked = fixed(ticket, before, answer, findings)
        save(verified=checked)
        _, reason = self.to_merged(
            ticket,
            f"Fixes from the review of {self.of.base}",
            fix_body(self.of.base, findings, answer, checked),
            tests,
            lambda pr: save(pr=pr),
        )
        return reason
