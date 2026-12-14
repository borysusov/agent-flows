"""One ticket's flow, on its own thread: from its issue to its merged PR, and every decision
between its steps."""

import collections
import contextlib
import re

from .. import process
from ..agent import steps
from ..agent.agent_step import Ticket, guard_read
from ..agent.findings import located as located_in
from ..agent.findings import numbered
from ..core import handoff, night_start_tag
from ..folder.kept_work import KeptWork
from ..folder.tickets import BY_YOU, TERMINAL_STOPS
from ..git import worktrees
from ..git.git_reads import changed_files
from ..git.protected_lines import added_lines, after_fix
from ..git.stale_docs import stale_docs
from ..git.worktrees import copy_env_files, free_branch, head, mark, open_worktree, undo_to
from ..github.issues import all_by_hand, by_hand_checks, merged_comment, signed, tested_criteria
from ..kinds import StopKind
from ..process import ran_over
from ..report.view import TAGS
from ..settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from ..stops import NightStop, Reason, TicketStop
from ..text import cut
from .fix_budget import TicketFixes
from .merge_flow import PrDraft

# what a kept ticket's record carries to the night that picks it up (#448)
CARRIED = (
    "summary",
    "partial",
    "protected",
    "tests",
    "changedTests",
    "coveredBy",
    "checks",
    "decisions",
    "pushed",
)

__all__ = ["Built", "TicketFlow", "kept_claim", "kept_findings", "resolve_follow_ups", "run_setup"]

# what a ticket's build leaves: its agent's `answer`, why the ticket is only partly done or ""
# (`partial`), the test writer's lines as they stand (`tests`) and its check record (`checks`)
Built = collections.namedtuple("Built", "answer partial tests checks")

# seconds a stop waits for a merge its call cut short to show on GitHub, and between looks
# (#504); one that shows later, a resumed night finds
LANDED_WAIT, LANDED_POLL = 10, 2


def run_setup(wt, of, view, agent_runs, stops):
    """Copy the env files `envFiles` names into a new worktree `wt` and run the night's `setup`
    (of `of`, a NightOf) there; return why it failed, or None. One that runs over raises a
    TicketStop: it stops this ticket (or the night's review) only (#223)."""
    copy_named_env_files(wt, of.cfg["envFiles"], agent_runs.say)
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


def copy_named_env_files(wt, names, say):
    """Copy the env files `names` into the worktree `wt`, each copy and each skip in night.log
    (#419)."""
    copied, skipped = copy_env_files(worktrees.repo_top(), wt, names)
    for rel in copied:
        say.log(f"copied {rel} into the worktree (envFiles)")
    for rel in skipped:
        say.log(f"envFiles names {rel}, not a git-ignored file in the checkout: not copied")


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
    """Ticket `n`'s PR merged ("night": the night fix's commits pushed): the follow-ups its runs
    resolved count now (#320)."""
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
        self.ticket_branch = parts.ticket_branch
        self.of = of  # the night's settings: a NightOf
        self.merging = merging  # a MergeFlow: the ticket's branch to merged
        self.kept_work = KeptWork(self.folder.kept_work, self.tickets.lock)  # #482

    def run(self, issue):
        """Ticket `issue` (a Candidate), on its own thread: open it, the test writer (unless
        the ticket's tests are off), the build, the ticket review and one fix try, then take it
        to merged and close its issue. A ticket whose work an earlier night kept goes on from
        it (#448). A problem anywhere raises a TicketStop, a failed setup a NightStop: the
        queue records the stop."""
        kept = self.tickets.night.get("keptWork", {}).get(str(issue.number))
        if kept and self.pick_up(issue, kept):
            return
        ticket, fixes, setup = self.open_ticket(issue)
        n, wt, files, cfg = ticket.number, ticket.worktree, self.files, fixes.cfg

        problem = files.write_ticket(n, wt, self.opener.snap)
        if problem:
            raise TicketStop(problem)
        self.keep_by_hand(n, wt)
        problem = run_setup(wt, self.of, self.view, self.agent_runs, self.stops)
        if problem:  # a failed setup stops the night
            raise NightStop(Reason(problem.kind, f"#{n} {problem}"))
        start = head(wt)
        tests, without, seams = self.acceptance_tests(ticket, cfg, setup, start)
        built = self.build(ticket, fixes, tests, start, without, seams)
        tests = built.tests
        files.changed_tests(n, wt, start, tests)  # for the ticket review
        partial, review, tests = self.review(ticket, fixes, tests, built.partial, built.checks)
        changed = files.changed_tests(n, wt, start, tests)

        def body(changed):
            return files.pr_body(n, wt, built.answer["message"], changed, partial, review)

        def answer(ticket, fixes, tests, complaint, at):  # a CI fix's test-wrong, PR open
            tests = self.answer_test_wrong(ticket, fixes, tests, complaint, at)
            now = files.changed_tests(n, wt, start, tests)
            if now != changed:  # the PR body's "Changed existing tests" line follows the fix
                self.ticket_branch.edit_body(ticket, body(now))
            return tests

        draft = PrDraft(
            f"{issue.title} (#{n})", body(changed), lambda pr: self.tickets.note(n, pr=pr)
        )
        pr = self.merging.run(ticket, draft, tests, fixes, answer)
        self.close(n, pr, partial)

    def finish(self, n, record, pr, labels):
        """Ticket `n`, stopped for an outside reason once its work was done (its `record`),
        runs again from where it stopped (#447), on its queue thread (#463): from its open PR
        `pr`, else (None) from opening it, to merged, on its worktree and branch as they are;
        `labels` its issue's now. A stop raises like run()'s."""
        wt = self.folder.worktree(n)
        ticket = Ticket(n, wt, record["branch"], pr, night_start_tag(self.of.date))
        self.tickets.again(n)
        self.take_on(ticket, record, labels)

    def pick_up(self, issue, record):
        """Ticket `issue`, whose work an earlier night kept (its `record`, #448), goes on from
        it: its open PR, retargeted to tonight's night branch, else a PR opened from its kept
        branch; the CI wait rebases it onto the night branch and merges it. Return False when
        nothing usable is left: the ticket then runs from the start."""
        n, branch = issue.number, record["kept"]["branch"]
        pr = self.ticket_branch.open_pr_of(branch)
        if not pr and not self.ticket_branch.pushed(branch):
            self.say.log(f"#{n} its kept work is gone: running it from the start")
            self.kept_work.drop(n)
            return False
        url = pr["url"] if pr else None
        setup = ticket_setup(ticket_cfg(self.of.cfg, issue.labels), issue.labels)
        carried = {k: record[k] for k in CARRIED if k in record}
        self.tickets.start(n, title=issue.title, branch=branch, setup=setup, pr=url, **carried)
        self.say.log(f"#{n} picking up its kept {f'PR {url}' if url else f'branch {branch}'}")
        self.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        process.run("git", "fetch", "origin", self.of.base)
        process.run("git", "fetch", "origin", branch)
        wt, start = self.folder.worktree(n), night_start_tag(self.of.date)
        ticket = Ticket(n, wt, branch, url, start, record["kept"].get("base"))
        self.open_worktree(ticket, f"origin/{branch}")
        if url:
            self.ticket_branch.retarget(url)
        self.take_on(ticket, record, issue.labels)
        return True

    def take_on(self, ticket, record, labels):
        """`ticket`, with its work done (its `record`) and its branch pushed, from where it is
        to merged: its PR (`ticket.pr`, else opened now), the CI wait, the merge (#447)."""
        n, wt = ticket.number, ticket.worktree
        fixes = TicketFixes.of(ticket_cfg(self.of.cfg, labels))
        partial = record.get("partial", "")
        changed = record.get("changedTests", [])
        body = self.files.pr_body(n, wt, record.get("summary", ""), changed, partial)
        draft = PrDraft(
            f"{record.get('title', '')} (#{n})", body, lambda url: self.tickets.note(n, pr=url)
        )
        tests = record.get("protected") or {}
        own = [*record.get("pushed", []), head(wt)]  # never a person's: #479
        merged = self.merging.run(ticket, draft, tests, fixes, own=own)
        self.close(n, merged, partial)
        self.kept_work.drop(n)  # merged: nothing kept any more (#482)

    def keep_by_hand(self, n, wt):
        """Ticket `n`'s criteria the owner checks by hand, with their commands, from its ticket
        file in `wt`: the night PR's checklist (#440)."""
        found = by_hand_checks((wt / handoff("ticket")).read_text())
        if found:
            self.tickets.note(n, byHand=found)

    def open_ticket(self, issue):
        """Record the ticket as started, assign it, open its worktree on a new branch from the
        night branch. Return (its Ticket, its TicketFixes, its setup)."""
        n = issue.number
        slug = re.sub(r"[^a-z0-9]+", "-", issue.title.lower()).strip("-")[:40]
        wt, branch = self.folder.worktree(n), f"ticket/{n}-{slug}"
        # its steps' existing tests: those at the night start, not an earlier ticket's (#437)
        ticket = Ticket(n, wt, branch, None, night_start_tag(self.of.date))
        cfg = ticket_cfg(self.of.cfg, issue.labels)
        setup = ticket_setup(cfg, issue.labels)
        # recorded before it's assigned: a crash in between leaves a trace a resumed night clears
        self.tickets.start(n, title=issue.title, branch=ticket.branch, setup=setup)
        self.view.doing("setting up its worktree")
        self.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        process.run("git", "fetch", "origin", self.of.base)
        self.open_worktree(ticket)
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

    def open_worktree(self, ticket, start=None):
        """Open `ticket`'s worktree on its branch, new from the night branch (or `start`, its
        kept branch: #448), once a worktree
        an earlier night left with that branch checked out is gone. One with uncommitted
        changes, or a worktree git won't add, stops this ticket only, not the night (#436)."""
        root, base = self.folder.worktrees, start or f"origin/{self.of.base}"
        try:
            kept = free_branch(ticket.branch, root)
            if not kept:
                open_worktree(ticket.worktree, root, "-B", ticket.branch, base)
        except RuntimeError as e:
            raise TicketStop(Reason(StopKind.WORKTREE, f"its worktree didn't open: {e}")) from e
        if kept:
            raise TicketStop(
                Reason(
                    StopKind.WORKTREE,
                    f"{ticket.branch} is checked out in {kept}, an earlier night's worktree "
                    "with uncommitted changes: commit or discard them, or remove that worktree",
                )
            )

    def acceptance_tests(self, ticket, cfg, setup, start):
        """The ticket's acceptance tests, before any code (HEAD at `start`): the test writer's,
        unless the ticket's tests are off, or the ticket file marks every criterion by hand
        and the script skips it (#321). Return (the lines no later agent may change, why no
        test writer's tests: None when it wrote some, else build.WITH_TESTS_OFF,
        build.ALL_BY_HAND or build.COVERED, and the seams the test writer named for the build
        to create, #445)."""
        if not setup["tests"]:  # the build writes the acceptance tests itself: none guarded
            return {}, steps.build.WITH_TESTS_OFF, []
        text = (ticket.worktree / handoff("ticket")).read_text()
        if all_by_hand(text):
            self.say.log(
                f"#{ticket.number} test writer skipped: every acceptance criterion is by hand"
            )
            return self.by_hand(ticket), steps.build.ALL_BY_HAND, []
        # read before the test writer runs: a ticket file it rewrites proves nothing (#321)
        return self.test_writer(ticket, cfg, start, tested_criteria(text))

    def test_writer(self, ticket, cfg, start, needed):
        """The test writer commits failing acceptance tests from the ticket alone, before any
        code (HEAD at `start`), or names the committed tests that cover each criterion of
        `needed`, the ticket's not by hand (#514). Return acceptance_tests()'s three: its own
        lines, which no later agent may change (#101), with None, and the seams its answer
        names for the build to create (#445); or none, build.COVERED and none."""
        n, wt = ticket.number, ticket.worktree
        answer, problem = self.agent_runs.step(steps.test_writer, ticket, cfg=cfg)
        if problem:
            raise TicketStop(problem)
        if answer["status"] == steps.test_writer.NO_TESTS:
            return self.covered(ticket, answer, needed), steps.build.COVERED, []
        files, tests = guard_read(lambda: (changed_files(wt, start), added_lines(wt, start)))
        return self.guard(n, wt, files, tests), None, steps.test_writer.seams(answer)

    def covered(self, ticket, answer, needed):
        """The test writer said no-tests: the committed tests its `answer` names must cover each
        criterion of `needed`, each file on the ticket's branch, or the ticket stops (#514).
        Kept for the build, the PR body and the report; no tests to guard."""
        n = ticket.number
        found = steps.test_writer.covered(answer, needed)
        problem = steps.test_writer.uncovered(ticket.worktree, found)
        if problem:
            raise TicketStop(problem)
        self.say.note(f"#{n} no new tests: committed tests cover each criterion")
        self.tickets.note(n, coveredBy=found)
        return {}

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
        return {}

    def build(self, ticket, fixes, tests, start, without=None, seams=()):
        """The build makes the tests pass, and may not touch the test writer's lines `tests`;
        `start`: where the ticket's work began; `without`: why no test writer ran, if none did;
        `seams`: the ones the test writer named, for it to create (#445). When it says a test
        writer's test is wrong, the test writer answers once and the build runs again (#373).
        Done, the branch must hold a change since `start`, the build's or only the test
        writer's (#505). Return what it leaves: a Built."""
        record = self.tickets.get(ticket.number)
        covered = record.get("coveredBy", []) if without == steps.build.COVERED else []
        facts = {"no_test_writer": without, "seams": seams, "covered": covered}
        while True:
            undo_at = mark(ticket.worktree)  # what a test-wrong undoes back to
            answer, problem = self.agent_runs.step(
                steps.build, ticket, cfg=fixes.cfg, tests=tests, facts=facts
            )
            if problem is None:
                break
            if problem.kind != StopKind.TEST_WRONG or not tests:  # no test writer's to answer
                raise TicketStop(problem)
            tests = self.answer_test_wrong(ticket, fixes, tests, problem, undo_at)
        problem = steps.build.changes(ticket, start)
        if problem:
            raise TicketStop(problem)
        partial = (answer.get("partial") or "").strip()
        if partial:
            self.tickets.note(ticket.number, partial=partial)
        checks = steps.build.check_record(answer)
        # kept with the ticket: the check record (#424), and for the night PR what it built
        # and the choices it made that the ticket didn't settle (#440)
        summary = str(answer.get("message", "")).strip()
        self.tickets.note(ticket.number, checks=checks, summary=summary)
        decided = steps.build.decisions(answer)
        if decided:
            self.tickets.note(ticket.number, decisions=decided)
        return Built(answer, partial, tests, checks)

    def answer_test_wrong(self, ticket, fixes, tests, complaint, start):
        """An agent that started at `start` (a Mark) says a test writer's test is wrong
        (`complaint`, a test-wrong Reason): a test-wrong changes nothing, so what the agent did
        is undone; then the test writer fixes or defends the test, once a ticket, and its answer
        goes to the agents after it. A second complaint stops the ticket, naming both and the
        answer. Return the test writer's lines `tests` as they stand after its answer, guarded
        anew."""
        n, wt = ticket.number, ticket.worktree
        undo_to(wt, start)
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
        self.files.test_answer(wt, complaint, reply)
        files, tests = guard_read(lambda: (changed_files(wt, before), after_fix(wt, before, tests)))
        files = list(dict.fromkeys(self.tickets.get(n).get("tests", []) + files))
        return self.guard(n, wt, files, tests)

    def review(self, ticket, fixes, tests, partial="", checks=()):
        """A fresh ticket review reads only this ticket's change and the build's check record
        `checks`, and answers the build's `partial` claim, if any; it and its fix run on the
        ticket's settings (`fixes`, its TicketFixes), as the CI fix and rebase do. Its findings
        get one fix try (none with maxFixTries 0), then a second review of those findings.
        Return (why the ticket is partly done, as the script keeps it, the first look's
        message, for the PR body, and the test writer's lines `tests`, as a test-wrong's answer
        left them), to take it to merged; findings that still stand raise a TicketStop."""
        n, wt = ticket.number, ticket.worktree
        answer, tests = self.reviewed(ticket, fixes, tests, partial=partial, checks=checks)
        # the claim is the first look's only: no agent after it reads it
        (wt / handoff("partial")).unlink(missing_ok=True)
        partial = self.kept_partial(n, partial, answer)
        found = answer["findings"]
        self.tickets.note(n, review=found)
        if not found:
            return partial, answer["message"], tests
        findings = kept_findings(self.say, wt, found, f"#{n} ticket review")  # the fix's input only
        if self.of.cfg["maxFixTries"] == 0:
            raise TicketStop(
                Reason(
                    StopKind.REVIEW,
                    f"the ticket review found (no fix tries with maxFixTries 0): {numbered(found)}",
                )
            )
        tests = self.fix_findings_once(ticket, fixes, tests, found, findings)
        return partial, answer["message"], tests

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

    def fix_findings_once(self, ticket, fixes, tests, found, findings):
        """One fix try (on the ticket's settings) of `findings`, the review's findings that
        point at real lines, then a second review of all it `found`: a dropped one is only left
        out of the fix's input (#320). Findings that still stand raise a TicketStop; else the
        ticket goes on to merged, with the test writer's lines `tests` returned as they
        stand."""
        n, cfg = ticket.number, fixes.cfg
        if not findings:  # nothing a fix could find: they stand as the review said them
            raise TicketStop(
                Reason(
                    StopKind.REVIEW,
                    f"the ticket review found (none points at a real line, so no fix ran): "
                    f"{numbered(found)}",
                )
            )
        self.say.note(
            f"#{n} ticket review: {len(findings)} findings, one fix try; worst: "
            f"{cut(findings[0], 100)}"
        )
        what = "ticket review findings"
        # the board shows "review fix agent running (<what>)"
        facts = {"findings": findings}
        _, reason = self.agent_runs.step(
            steps.review_fix, ticket, cfg=cfg, tests=tests, facts=facts, trying=what
        )
        if reason:
            raise TicketStop(
                Reason(reason.kind, f"{what}; {reason}. The review found: {numbered(found)}")
            )
        # the second look checks every finding, the ones the fix never read too
        answer, tests = self.reviewed(ticket, fixes, tests, findings=found)
        still = answer["findings"]
        # kept: a later fix agent (CI, rebase) reads them as context for its own problem
        self.tickets.note(n, reviewAfterFix=still)
        if still:
            raise TicketStop(
                Reason(
                    StopKind.REVIEW,
                    f"the ticket review's findings still stand after a fix try: {numbered(still)}",
                )
            )
        return tests

    def reviewed(self, ticket, fixes, tests, partial="", findings=None, checks=()):
        """One ticket review of this ticket's diff and its red flags, on the ticket's settings
        (`fixes`, its TicketFixes), answering the build's `partial` claim if any, with the
        build's check record `checks` (the first look's only: the fix changes the code after
        it); return (its answer, the test writer's lines `tests`). A test-wrong on them (too
        slow, the wrong level, or against the ticket) gets the test writer's one answer, then
        the review runs again (#451), without the check record once the test writer changed its
        test. A red flag its answer leaves unexplained stops the ticket
        (#420). With `findings`, the second look: it checks only whether those still stand."""
        while True:
            # what a test-wrong undoes back to; with no test writer's lines, none is answered
            start = mark(ticket.worktree) if tests else None
            diff = process.run("git", "diff", f"origin/{self.of.base}...HEAD", cwd=ticket.worktree)
            facts = {"diff": diff, "stale": stale_docs(ticket.worktree, diff), "partial": partial}
            answer, problem = self.agent_runs.step(
                steps.ticket_review,
                ticket,
                cfg=fixes.cfg,
                facts={**facts, "findings": findings, "checks": checks},
            )
            if problem is None:
                break
            if problem.kind != StopKind.TEST_WRONG or not tests:  # no test writer's to answer
                raise TicketStop(problem)
            tests = self.answer_test_wrong(ticket, fixes, tests, problem, start)
            if head(ticket.worktree) != start.commit:  # the test changed: the record is stale
                checks = ()  # so the review runs the quick checks itself
        self.red_flags_explained(ticket, diff, answer, findings is None)
        return answer, tests

    def red_flags_explained(self, ticket, diff, answer, first):
        """A red flag of `diff` the review's `answer` leaves unexplained stops the ticket
        (#420); the `first` look's reasons are kept for the night PR (#440)."""
        flags = steps.ticket_review.flags(ticket, diff)
        left = steps.ticket_review.unexplained(flags, answer)
        if left:
            raise TicketStop(
                Reason(
                    StopKind.REVIEW,
                    f"the ticket review left red flags unexplained: {'; '.join(left)}",
                )
            )
        if first and flags:
            self.tickets.note(ticket.number, redFlags=steps.ticket_review.accepted(flags, answer))

    def landed(self, n, until):
        """The night stops while ticket `n` is in flight: a merge call the stop cut short may
        have gone through on GitHub (#504). Read its PR's state, waiting until the clock's
        `until` for a merge GitHub is still making; merged, it is closed, its branch and
        worktree go and its kept work is dropped, as after any merge. Return whether it
        merged. GitHub not answering: not merged, and a resumed night reads it."""
        record = self.tickets.get(n)
        if record.get("status") == "merged":  # its own thread got the answer first
            return True
        pr = record.get("pr")
        if not pr or not self.merging.was_merging(n):
            return False
        self.say.log(f"#{n} was inside its merge as the night stopped: reading its PR")
        clock = process.Clock()
        try:
            state = self.github.json("pr", "view", pr, "--json", "state")["state"]
            while state == "OPEN" and clock.now() < until:
                clock.sleep(LANDED_POLL)
                state = self.github.json("pr", "view", pr, "--json", "state")["state"]
        except (RuntimeError, KeyError, TypeError, ValueError):
            return False
        if state != "MERGED":
            return False
        self.close(n, pr, record.get("partial", ""))
        with contextlib.suppress(RuntimeError, OSError):  # as after any merge: branch, worktree
            self.ticket_branch.remove(record.get("branch"), self.folder.worktree(n))
        self.kept_work.drop(n)  # merged: nothing kept any more (#482)
        return True

    def close(self, n, pr, partial):
        """Ticket `n`'s PR merged: record it and log it, then close its issue (a partial one's
        stays open, with why). The merge is written first: a comment or close GitHub fails
        after it is logged, and the ticket stays merged (#476)."""
        if not self.tickets.merged(n):  # Ctrl+C or a crash stopped it first
            why = self.tickets.get(n).get("reason") or BY_YOU
            stays = why if why in TERMINAL_STOPS else f"stopped: {why}"
            self.say.log(f"#{n} merged into {self.of.base}, but it stays {stays}")
            return
        self.say.events.merged(n)  # a partial one too: the timeline times it (#484 L1)
        resolve_follow_ups(self.tickets, self.folder, n)
        comment = signed(merged_comment(self.of.base, pr, partial))
        if partial:  # its issue stays open, with why (#251)
            self.github.try_gh("issue", "comment", str(n), "--body", comment, safe_to_repeat=False)
            self.say.log(f"#{n} is partial, so its issue stays open")
            return
        self.github.try_gh("issue", "close", str(n), "--comment", comment, safe_to_repeat=False)
