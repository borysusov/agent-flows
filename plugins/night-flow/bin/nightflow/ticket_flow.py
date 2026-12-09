"""One ticket's flow, on its own thread: from its issue to its merged PR, and every decision
between its steps."""

import collections
import re

from . import process, steps, worktrees
from .agent_step import Ticket, guard_read
from .core import handoff
from .findings import located as located_in
from .fix_budget import TicketFixes
from .git_reads import changed_files
from .issues import all_by_hand, merged_comment, signed
from .kinds import StopKind
from .merge_flow import PrDraft
from .process import ran_over
from .protected_lines import added_lines, after_fix
from .report import findings_md, numbered
from .settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from .stale_docs import stale_docs
from .stops import NightStop, Reason, TicketStop
from .text import cut
from .tickets import BY_YOU
from .view import TAGS
from .worktrees import copy_env_files, head, open_worktree

__all__ = ["Built", "TicketFlow", "kept_claim", "kept_findings", "resolve_follow_ups", "run_setup"]

# what a ticket's build leaves: its agent's `answer`, why the ticket is only partly done or ""
# (`partial`), the test writer's lines as they stand (`tests`) and the commit its last run
# started from (`start`)
Built = collections.namedtuple("Built", "answer partial tests start")


def run_setup(wt, of, view, agent_runs, stops):
    """Copy the git-ignored .env* files into a new worktree `wt` and run the night's `setup`
    (of `of`, a NightOf) there; return why it failed, or None. One that runs over raises a
    TicketStop: it stops this ticket (or the night's review) only (#223)."""
    copy_env_files(worktrees.repo_top(), wt)
    setup = of.cfg["setup"]
    if not setup:
        return None
    view.doing("running setup")
    code, output = process.run_command(
        setup, wt, agent_runs.env(wt, setup=True), stopping=stops.stopping
    )
    if code is None:  # it may hang on this ticket only: the night goes on
        raise TicketStop(Reason(StopKind.SETUP, f"setup `{setup}` {ran_over()}"))
    if not code:
        return None
    return Reason(StopKind.SETUP, f"setup failed: {output[-1000:]}")


def kept_findings(say, wt, findings, lead):
    """The `findings` whose every `file:line` is a real line in `wt`: only those go to a fix.
    Each other one is logged on `say`, led by `lead` (#320)."""
    kept, dropped = located_in(wt, findings)
    for pointer, f in dropped:
        say.log(f"{lead} finding dropped, {pointer} is no line here: {f}", kind=StopKind.CLAIM)
    return kept


def kept_claim(claim, answer):
    """Why the ticket is only partly done, as the script keeps it: the build's `claim`, unless
    the ticket review's `answer` rejects it (#320). A review that doesn't say keeps the claim,
    so the issue stays open."""
    return "" if answer.get("partial") == "rejected" else claim


def resolve_follow_ups(tickets, folder, n):
    """Ticket `n`'s PR merged ("night": the night fix's): the follow-ups its runs resolved
    count now (#320)."""
    with tickets.lock:
        folder.resolve_follow_ups(n)


class TicketFlow:
    """One ticket, on its own thread: open it, the test writer (unless the ticket's tests are
    off), the build, the ticket review and one fix try, then take it to merged (MergeFlow) and
    close its issue. Every decision between its steps is made here; a stop is raised."""

    def __init__(self, parts, of, merging):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.github, self.folder, self.stops = parts.github, parts.folder, parts.stops
        self.agent_runs, self.files, self.opener = parts.agent_runs, parts.files, parts.opener
        self.of = of  # the night's settings: a NightOf
        self.merging = merging  # a MergeFlow: the ticket's branch to merged

    def run(self, issue):
        """Ticket `issue` (a Candidate), on its own thread: open it, the test writer (unless the ticket's tests
        are off), the build, the ticket review and one fix try, then take it to merged and close its
        issue. A problem anywhere raises a TicketStop, a failed setup a NightStop: the queue
        records the stop."""
        ticket, fixes, setup = self.open_ticket(issue)
        n, wt, files, cfg = ticket.number, ticket.worktree, self.files, fixes.cfg

        problem = files.write_ticket(n, wt, self.opener.snap)
        if problem:
            raise TicketStop(problem)
        problem = run_setup(wt, self.of, self.view, self.agent_runs, self.stops)
        if problem:  # a failed setup stops the night
            raise NightStop(Reason(problem.kind, f"#{n} {problem}"))
        start = head(wt)
        tests = self.acceptance_tests(ticket, cfg, setup, start)
        built = self.build(ticket, fixes, tests)
        tests = built.tests
        files.changed_tests(n, wt, built.start, tests, start)  # for the ticket review
        problem, partial = self.review(ticket, tests, built.partial)
        if problem:
            raise TicketStop(problem)
        changed = files.changed_tests(n, wt, built.start, tests, start)
        body = files.pr_body(n, wt, built.answer["message"], changed, partial)
        draft = PrDraft(f"{issue.title} (#{n})", body, lambda pr: self.tickets.note(n, pr=pr))
        pr, reason = self.merging.run(ticket, draft, tests, fixes, self.answer_test_wrong)
        if reason:
            raise TicketStop(reason)
        self.close(n, pr, partial)

    def open_ticket(self, issue):
        """Record the ticket as started, assign it, open its worktree on a new branch from the
        night branch. Return (its Ticket, its TicketFixes, its setup)."""
        n = issue.number
        slug = re.sub(r"[^a-z0-9]+", "-", issue.title.lower()).strip("-")[:40]
        wt, branch = self.folder.worktree(n), f"ticket/{n}-{slug}"
        ticket = Ticket(n, wt, branch, None, f"origin/{self.of.base}")
        cfg = ticket_cfg(self.of.cfg, issue.labels)
        setup = ticket_setup(cfg, issue.labels)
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
        return ticket, TicketFixes.of(cfg), setup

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

    def build(self, ticket, fixes, tests):
        """The build makes the tests pass, and may not touch the test writer's lines `tests`.
        When it says a test writer's test is wrong, the test writer answers once and the build
        runs again (#373). Return what it leaves: a Built."""
        while True:
            start = head(ticket.worktree)
            answer, problem = self.agent_runs.step(steps.build, ticket, cfg=fixes.cfg, tests=tests)
            if problem is None:
                break
            if problem.kind != StopKind.TEST_WRONG or not tests:  # no test writer's to answer
                raise TicketStop(problem)
            tests = self.answer_test_wrong(ticket, fixes, tests, problem, start)
        partial = (answer.get("partial") or "").strip()
        if partial:
            self.tickets.note(ticket.number, partial=partial)
        return Built(answer, partial, tests, start)

    def answer_test_wrong(self, ticket, fixes, tests, complaint, start):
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
        answered = fixes.test_answer  # the first complaint and its answer, as one text
        if answered:
            raise TicketStop(
                Reason(
                    StopKind.TEST_WRONG, f"{complaint}, after the test writer's answer: {answered}"
                )
            )
        self.say.note(f"#{n} {cut(str(complaint), 100)}; the test writer answers it once")
        before = head(wt)
        facts = {"complaint": str(complaint)}
        answer, problem = self.agent_runs.step(
            steps.test_answer, ticket, cfg=fixes.cfg, facts=facts
        )
        if problem:
            raise TicketStop(Reason(problem.kind, f"{complaint}; then {problem}"))
        said = "fixed its test" if answer["status"] == "done" else "says its test is right"
        reply = f"the test writer {said}: {answer['message']}"
        fixes.test_answer = f"{complaint}; {reply}"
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
        findings = kept_findings(self.say, wt, found, f"#{n} ticket review")  # the fix's input only
        if self.of.cfg["maxFixTries"] == 0:
            return Reason(
                StopKind.REVIEW,
                f"the ticket review found (no fix tries with maxFixTries 0): {numbered(found)}",
            ), partial
        return self.fix_findings_once(ticket, tests, found, findings), partial

    def kept_partial(self, n, partial, answer):
        """The build's `partial` claim as the ticket review's `answer` leaves it (#320)."""
        kept = kept_claim(partial, answer)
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
        resolve_follow_ups(self.tickets, self.folder, n)
        comment = signed(merged_comment(self.of.base, pr, partial))
        if partial:  # its issue stays open, with why (#251)
            self.github.gh("issue", "comment", str(n), "--body", comment, safe_to_repeat=False)
            self.say.log(f"#{n} merged; partial, so its issue stays open")
            return
        self.github.gh("issue", "close", str(n), "--comment", comment, safe_to_repeat=False)
        self.say.events.merged(n)
