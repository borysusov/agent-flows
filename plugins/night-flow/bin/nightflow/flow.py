"""The flow: the night as a story, and every decision between its steps."""

import datetime
import json
import os
import re

from . import steps
from .agent_step import Ticket
from .core import NIGHT, POLL, handoff
from .errors import NetworkError, NightStop, Stopped, TicketStop
from .issues import all_by_hand, merged_comment
from .kinds import Reason, reason_of
from .process import clock, pause, ran_over, run, run_command
from .protected_lines import added_lines, merge_protected
from .report import findings_md, fix_body, numbered, proved
from .settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from .shipping import FixBudget, WaitRules, merge_result, timed_out, wait_start, wait_step
from .stale_docs import stale_docs
from .text import cut, names, who
from .tickets import BY_YOU
from .view import TAGS
from .worktrees import (
    close_worktree,
    copy_env_files,
    exclude_night_folder,
    head,
    open_worktree,
    repo_top,
)

__all__ = ["Flow"]  # Stop and go_on are this module's own


class Stop(Exception):
    """The flow ends one ticket early with `reason` (a Reason); with `night`, the whole night
    stops too. Raised and caught in this module only."""

    def __init__(self, reason, night=False):
        super().__init__(reason)
        self.reason, self.night = reason, night


def go_on(problem, night=False):
    """Go on with the ticket, or, with a `problem` (a Reason), stop it there."""
    if problem:
        raise Stop(problem, night)


class Flow:
    """The night as a story: open it; take each ticket from its issue to its merged PR; then
    the night's review and its fix, the cleanup and the report. Every decision (stop, one fix
    try, re-run, merge) is made here. Steps and parts only report what they found."""

    def __init__(self, night):
        self.night = night  # its state and its parts: runner, queue, shipper, files, cleanup
        self.budgets = {}  # worktree -> its FixBudget

    # -- the night -------------------------------------------------------------
    def run(self):
        """The whole night: open it, run its queue, end it. Return the exit code."""
        snap = self.open_night()
        self.night.queue.run_queue(snap, self.ticket)
        return self.end()

    def open_night(self):
        """Before the first ticket: the preflight, the night branch and its queue, and what an
        earlier start of this night left behind. Return the queue as the night started."""
        self.night.preflight()
        snap = self.night.open_night()
        self.night.protection()
        self.night.runner.clear_tmp()
        self.night.cleanup.retry_cut_off()
        self.night.queue.record_known_failures()
        # the pid tells a later report whether a ticket still `running` lost its night
        self.night.record(NIGHT, pid=os.getpid(), repo=self.night.repo)
        self.night.log(
            f"queue: {snap['tickets']}, cap {self.night.cap}, model {self.night.cfg['model']}",
            not self.night.view.live,
        )
        return snap

    def end(self, review=True):
        """The night's end: its review and fix if any ticket merged, the cleanup, then the
        report. Return the exit code."""
        if review and self.night.tickets.numbers("merged"):
            self.night_review()
        self.night.cleanup.clean_stopped()
        self.night.cleanup.clear_worktrees()
        self.night.cleanup.clear_labels()
        self.night.cleanup.person_commits()
        self.night.runner.clear_tmp()
        self.night.branch_state()
        return self.night.report()

    # -- one ticket --------------------------------------------------------------
    def ticket(self, issue):
        """One ticket, on its own thread: open it, the test writer (unless the ticket's tests
        are off), the build, the ticket review and one fix try, then ship it and close its
        issue. A problem anywhere stops the ticket; a failed setup stops the night."""
        ticket, cfg, setup = self.open_ticket(issue)
        n, wt, files = ticket.number, ticket.worktree, self.night.files

        def on_pr(pr):
            self.night.record(n, pr=pr)

        try:
            go_on(files.write_ticket(n, wt))
            go_on(self.run_setup(wt), night=True)
            start = head(wt)
            tests = self.acceptance_tests(ticket, cfg, setup, start)
            built = head(wt)  # the build starts here
            answer, partial = self.build(ticket, cfg, tests)
            files.changed_tests(n, wt, built, tests, start)  # for the ticket review
            go_on(self.review(ticket, tests))
            changed = files.changed_tests(n, wt, built, tests, start)
            body = files.pr_body(n, wt, answer["message"], changed, partial)
            pr, reason = self.ship(ticket, f"{issue['title']} (#{n})", body, tests, on_pr)
            go_on(reason)
            self.close(n, pr, partial)
        except Stop as stop:
            if stop.night:
                self.night.stop_night(Reason(stop.reason.kind, f"#{n} {stop.reason}"), n)
            else:
                self.night.skip(n, stop.reason)

    def open_ticket(self, issue):
        """Record the ticket as started, assign it, open its worktree on a new branch from the
        night branch. Return (its Ticket, its settings, its setup)."""
        n = issue["number"]
        slug = re.sub(r"[^a-z0-9]+", "-", issue["title"].lower()).strip("-")[:40]
        ticket = Ticket(n, self.night.state / "wt" / str(n), f"ticket/{n}-{slug}", None)
        cfg = ticket_cfg(self.night.cfg, issue["labels"])
        setup = ticket_setup(cfg, issue["labels"])
        # recorded before it's assigned: a crash in between leaves a trace a resumed night clears
        self.night.tickets.start(n, title=issue["title"], branch=ticket.branch, setup=setup)
        self.night.view.doing("setting up its worktree")
        self.night.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        run("git", "fetch", "origin", self.night.base)
        base = f"origin/{self.night.base}"
        open_worktree(ticket.worktree, self.night.state / "wt", "-B", ticket.branch, base)
        unknown = unknown_labels(issue["labels"])
        if unknown:
            self.night.note(
                f"#{n} ignoring unknown label(s): {', '.join(unknown)}", warn=True, kind="config"
            )
        with self.night.view.lock:
            self.night.view.tags[n] = [TAGS[x] for x in issue["labels"] if x in TAGS]
        self.night.log(f"#{n} {setup_text(setup)}")
        return ticket, cfg, setup

    def run_setup(self, wt):
        """Copy the git-ignored .env* files into a new worktree and run the config's `setup`
        there; return why it failed, or None. One that runs over stops this ticket only."""
        copy_env_files(repo_top(), wt)
        if not self.night.cfg["setup"]:
            return None
        self.night.view.doing("running setup")
        setup = self.night.cfg["setup"]
        code, output = run_command(
            setup, wt, self.night.runner.env(wt, setup=True), stopping=self.night.halted
        )
        if code is None:  # it may hang on this ticket only: the night goes on (#223)
            raise TicketStop(Reason("setup", f"setup `{setup}` {ran_over()}"))
        if not code:
            return None
        return Reason("setup", f"setup failed: {output[-1000:]}")

    def acceptance_tests(self, ticket, cfg, setup, start):
        """The ticket's acceptance tests, before any code (HEAD at `start`): the test writer's,
        unless the ticket's tests are off, or the ticket file marks every criterion by hand
        and the script skips it (#321). Return the lines no later agent may change."""
        if not setup["tests"]:
            return self.no_tests(ticket.worktree)
        if all_by_hand((ticket.worktree / handoff("ticket")).read_text()):
            self.night.log(
                f"#{ticket.number} test writer skipped: every acceptance criterion is by hand"
            )
            return self.by_hand(ticket, skipped=True)
        return self.test_writer(ticket, cfg, start)

    def test_writer(self, ticket, cfg, start):
        """The test writer commits failing acceptance tests from the ticket alone, before any
        code (HEAD at `start`). Return its own lines, which no later agent may change (#101)."""
        n, wt = ticket.number, ticket.worktree
        answer, problem = self.night.runner.run_step(steps.test_writer, ticket, cfg=cfg)
        go_on(problem)
        if answer["status"] == steps.test_writer.NO_TESTS:
            # nothing a test can check, and the ticket marks every criterion by hand (its
            # verify checked): the build still runs, as with tests off
            return self.by_hand(ticket)
        files = run("git", "diff", "--name-only", f"{start}..HEAD", cwd=wt).splitlines()
        tests = added_lines(wt, start)
        self.night.record(n, tests=files, protected=tests)
        self.night.files.protected_tests(wt, tests)
        return tests

    def by_hand(self, ticket, skipped=False):
        """Every acceptance criterion is by hand: no tests to guard, and the build still runs,
        as with tests off. `skipped`: the script saw it and ran no test writer."""
        n = ticket.number
        self.night.note(f"#{n} no automated tests: criteria are by hand")
        self.night.record(n, noTests=True, **({"testWriterSkipped": True} if skipped else {}))
        (ticket.worktree / handoff("no-test-writer")).write_text(
            "The test writer found no criterion a test can check: every acceptance "
            "criterion is by hand. Write no acceptance tests.\n"
        )
        return {}

    def no_tests(self, wt):
        """Tests off: the build writes the acceptance tests itself, so none are guarded."""
        (wt / handoff("no-test-writer")).write_text(
            "No test writer ran for this ticket: write its acceptance tests yourself first.\n"
        )
        return {}

    def build(self, ticket, cfg, tests):
        """The build makes the tests pass, and may not touch the test writer's lines. Return
        (its answer, why the ticket is only partly done or "")."""
        answer, problem = self.night.runner.run_step(steps.build, ticket, cfg=cfg, tests=tests)
        go_on(problem)
        partial = (answer.get("partial") or "").strip()
        if partial:
            self.night.record(ticket.number, partial=partial)
        return answer, partial

    def review(self, ticket, tests):
        """A fresh ticket review reads only this ticket's change. Its findings get one fix try
        (none with maxFixTries 0), then a second review of those findings. Return a reason to
        stop the ticket (the findings that still stand), or None to ship."""
        n, wt = ticket.number, ticket.worktree
        findings = self.reviewed(ticket)
        self.night.record(n, review=findings)
        if not findings:
            return None
        if self.night.cfg["maxFixTries"] == 0:
            return Reason(
                "review",
                f"the ticket review found (no fix tries with maxFixTries 0): {numbered(findings)}",
            )
        (wt / handoff("review-findings")).write_text(findings_md(f"#{n}", findings))
        self.night.note(
            f"#{n} ticket review: {len(findings)} findings, one fix try; worst: "
            f"{cut(findings[0], 100)}"
        )
        what = "ticket review findings"
        self.night.view.thread.trying = what  # the board shows "fix agent running (<what>)"
        _, reason = self.night.runner.run_step(steps.review_fix, ticket, tests=tests)
        if reason:
            return Reason(reason.kind, f"{what}; {reason}. The review found: {numbered(findings)}")
        still = self.reviewed(ticket)
        # kept: a later fix agent (CI, rebase) reads them as context for its own problem
        self.night.record(n, reviewAfterFix=still)
        if still:
            return Reason(
                "review",
                f"the ticket review's findings still stand after a fix try: {numbered(still)}",
            )
        return None

    def reviewed(self, ticket):
        """One ticket review of this ticket's diff; return its findings. With
        handoff("review-findings") in the worktree, it checks only whether those still stand."""
        wt = ticket.worktree
        diff = run("git", "diff", f"origin/{self.night.base}...HEAD", cwd=wt)
        (wt / handoff("diff")).write_text(diff + "\n")
        stale, found = wt / handoff("stale-docs"), stale_docs(wt, diff)
        if found:
            stale.write_text(found)
        elif stale.exists():
            stale.unlink()
        answer, problem = self.night.runner.run_step(steps.ticket_review, ticket)
        if problem:
            raise TicketStop(problem)
        return answer["findings"]

    def close(self, n, pr, partial):
        """Ticket `n`'s PR merged: record it, log it, and close its issue (a partial one's
        stays open, with why)."""
        if not self.night.tickets.merged(n):  # Ctrl+C stopped it first: a resumed night closes it
            self.night.log(f"#{n} merged into {self.night.base}, but it stays {BY_YOU}")
            return
        comment = self.night.signed(merged_comment(self.night.base, pr, partial))
        if partial:  # its issue stays open, with why (#251)
            self.night.github.gh("issue", "comment", str(n), "--body", comment, retry=False)
            self.night.log(f"#{n} merged; partial, so its issue stays open")
            return
        self.night.github.gh("issue", "close", str(n), "--comment", comment, retry=False)
        self.night.log(f"#{n} merged")

    # -- shipping a branch: push, the CI wait, fixes -------------------------------
    def ship(self, ticket, title, body, tests, on_pr):
        """Take `ticket`'s branch (a Ticket with no PR yet) to merged: rebase it, push it, open
        its PR into the night branch, and wait for its checks; the wait merges it once they
        pass. Up to maxFixTries CI fix runs while red, a rebase on conflict; a PR that gets no
        check at all stops: night-flow merges only what CI checked (#262). Return (pr, None)
        once merged, else (pr, reason)."""
        budget, own, conflict = self.budget(ticket.worktree), [], False
        while True:
            reason = self.rebase_for(ticket, tests, budget, conflict)
            reason = reason or self.night.shipper.foreign_push(ticket.branch, ticket.pr, own)
            if reason:
                return ticket.pr, reason
            ticket = self.push(ticket, title, body, own, on_pr)
            result, detail = self.ci_wait(ticket, conflict, own)
            if result == "merged":
                self.night.shipper.merged(ticket)
                return ticket.pr, None
            reason = self.after_wait(ticket, result, detail, tests, budget)
            if reason:
                return ticket.pr, reason
            conflict = result == "conflict"

    def budget(self, wt):
        """The worktree's FixBudget: maxFixTries per problem, twice that in all."""
        if wt not in self.budgets:
            tries = self.night.cfg["maxFixTries"]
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
            return Reason("rebase", f"{ticket.pr} still conflicts with {self.night.base} {why}")
        return None

    def push(self, ticket, title, body, own, on_pr):
        """Push the branch, keeping its head in `own`, and open its PR the first time; return
        the Ticket with its PR."""
        pushed = self.night.shipper.push(ticket)
        if pushed:
            own.append(pushed)
        if ticket.pr is None:
            pr = self.night.shipper.open_pr(ticket, title, body)
            on_pr(pr)
            ticket = ticket._replace(pr=pr)
            self.night.log(f"{who(ticket.number)} PR {pr}")
        return ticket

    def ci_wait(self, ticket, settle, own):
        """The CI wait, with the ticket's machine slot free meanwhile; a fix or a rebase after
        it takes the slot back first."""
        with self.night.queue.parked_while(ticket.number):
            result, detail = self.wait(ticket, settle, own or None)
        if result in ("red", "conflict"):  # a fix or a rebase runs on the machine
            self.night.queue.take_slot(ticket.number)
        return result, detail

    def after_wait(self, ticket, result, detail, tests, budget):
        """What a CI wait that didn't merge leads to: a stop (its reason), or None to push and
        wait again (after a CI fix, or for a rebase on conflict)."""
        n, pr = ticket.number, ticket.pr
        if result == "no-ci":
            minutes = self.night.no_ci_wait // 60
            self.night.note(f"{who(n)} no CI checks ran on {pr}", warn=True, kind="no-ci")
            return Reason(
                "no-ci",
                f"no CI checks ran on {pr} within {minutes} minutes: night-flow merges only "
                "what CI checked; check that the repo's CI runs on pull requests into night/**",
            )
        if result == "stop":
            return detail
        if result == "red":
            why = budget.take("ci")
            if why:
                return Reason("ci", f"CI still red {why} ({names(detail)}): {pr}")
            return self.fix_ci(ticket, detail, tests, budget.attempt("ci"))
        # a conflict: each rebase for one is a rebase try, and the next look waits a poll
        self.night.note(f"#{n} PR conflicts with {self.night.base}, rebasing", kind="rebase")
        return None

    def rebase(self, ticket, tests):
        """Rebase `ticket`'s branch onto the night branch. On a conflict, rebase agents run from
        the ticket's fix budget (maxFixTries rebase tries, twice maxFixTries in all), each checked
        like a fix agent: a changed line of the test writer's stops at once. Return a reason to
        stop the ticket, or None once the branch sits on the night branch."""
        if self.night.shipper.rebase_onto_night(ticket):
            return None
        budget, onto = self.budget(ticket.worktree), f"origin/{self.night.base}"
        while True:
            why = budget.take("rebase")
            if why:
                return Reason(
                    "rebase", f"could not rebase {ticket.branch} onto {self.night.base} {why}"
                )
            attempt = budget.attempt("rebase")
            self.night.note(
                f"#{ticket.number} rebase conflict, rebase agent try {attempt}", kind="rebase"
            )
            self.night.view.thread.trying = f"{attempt}: conflict with {self.night.base}"
            facts = {"onto": onto}
            _, problem = self.night.runner.run_step(steps.rebase, ticket, tests=tests, facts=facts)
            if problem:
                return Reason(problem.kind, f"rebase conflict; {problem}")
            if self.night.shipper.on_night_branch(ticket):
                return None

    def fix_ci(self, ticket, failed, tests, attempt):
        """CI is red after a re-run: one CI fix on `ticket`'s branch. Return a reason to stop
        the ticket, or None when there is a fix commit to push."""
        log = self.night.shipper.failed_logs(failed)
        what = f"CI red ({names(failed)})"
        self.night.note(f"#{ticket.number} {what}, fix try {attempt}", kind="ci")
        self.night.view.thread.trying = f"{attempt}: {what}"  # the board: "fix agent running (...)"
        facts = {"checks": names(failed), "log": log}
        _, problem = self.night.runner.run_step(steps.ci_fix, ticket, tests=tests, facts=facts)
        return Reason(problem.kind, f"{what}; {problem}") if problem else None

    def wait(self, ticket, settle=False, own=None):
        """Wait for the checks on the head commit of `ticket`'s PR, one look per poll, and
        merge it once they pass. The checks: every GitHub Actions check, each check a ruleset or branch
        protection requires, and with requiredChecks set in the per-repo file only those (#117).
        Only a head commit seen green on GREEN_POLLS polls in a row merges, by its SHA, so a
        push in between waits again. `settle`: a poll first (after a rebase for a conflict,
        GitHub may still say dirty). Returns (result, detail): ("merged", None), ("conflict",
        None), ("red", failed checks after one re-run), ("no-ci", head SHA) when no check showed
        on the head commit within no_ci_wait and none is required, or ("stop", reason)."""
        pr, state = ticket.pr, wait_start(clock())
        if settle:
            pause(POLL)
        while True:
            if self.night.stopping:  # Ctrl+C or a crash: this ticket is already marked stopped
                raise Stopped
            if clock() >= state["deadline"]:  # no look once the wait is over
                return timed_out(pr)[1:]
            try:  # a closed lid or a drop: look again, until CI_TIMEOUT (#290)
                state, action = self.look(state, ticket, own)
            except NetworkError as e:  # the look didn't happen: its state stays as it was
                self.night.shipper.offline(pr, e)
                continue
            if action[0] == "done":
                return action[1], action[2]
            self.night.shipper.waiting(state)
            pause(POLL)

    def look(self, state, ticket, own):
        """One look of the CI wait: what GitHub says, wait_step()'s decision, and its re-run
        or merge. Return (state, action); a NetworkError on any call throws, and the wait
        keeps the state it had."""
        shown, pr = state["outside"], ticket.pr
        v, took = self.night.shipper.look(pr)
        required, only = self.night.shipper.gates()
        rules = WaitRules(required, only, self.night.no_ci_wait, own)
        state, action = wait_step(state, v, clock(), took, pr, rules)
        if state["outside"] != shown:  # outside checks: in the report
            self.night.shipper.outside(ticket, state["outside"])
        if action[0] == "rerun":
            self.night.shipper.rerun(pr, action[1])
        elif action[0] == "merge":
            return self.merge(state, ticket, action[1])
        return state, action

    def merge(self, state, ticket, sha):
        """The checks passed: merge, unless the ticket's issue changed meanwhile (a stop).
        Return (state, action) as merge_result() decides from GitHub's answer."""
        edited = self.night.shipper.issue_changed(ticket)
        if edited:
            return state, ("done", "stop", edited)
        refused = self.night.shipper.merge(ticket.pr, sha)
        if refused:
            self.night.shipper.merge_refused(ticket.pr, refused)
        return merge_result(state, refused, ticket.pr)

    # -- the night's review and its fix ----------------------------------------------
    def night_review(self):
        """Review the whole night branch while the owner sleeps, then fix what it found; the
        report shows both in the morning. Neither stopping loses the night's report."""
        with self.night.view.owner("night"):
            self.night.runner.open_tmp("night")
            merged = self.night.tickets.numbers("merged")
            self.night.view.doing("setting up the review")
            wt = self.open_night_worktree()
            self.night.files.night_review(wt, merged)
            # the review runs the fast checks (lint, types, unit tests): it needs the dependencies
            setup_error = self.run_setup(wt)
            note = ""
            if setup_error:
                self.night.log(
                    f"review: {setup_error}; reviewing by reading only", kind="review-run"
                )
                (wt / handoff("setup-failed")).write_text(setup_error + "\n")
                note = f"The review read the code without running the tests: {setup_error}\n\n"
            self.night.log(f"reviewing {self.night.base} ({len(merged)} merged tickets)")
            try:
                findings = self.review_night(wt, note)
                if findings:
                    self.fix_review(wt, findings, setup_error)
            except (TicketStop, NightStop) as e:  # the cap, or a usage limit that resets too late
                if isinstance(e, NightStop):
                    self.night.stop_night(reason_of(e))
                (self.night.state / "review.md").write_text(f"{note}Review stopped: {e}")
                self.night.log(f"review stopped: {e}", kind="review-run")
            except RuntimeError as e:  # a failed review must not lose the night's report
                self.night.log(f"review failed: {e}", kind="review-run")
            finally:
                close_worktree(wt, self.night.state / "wt")
                self.night.runner.close_tmp("night")

    def open_night_worktree(self):
        """The night review's worktree: the night branch, detached. Return it."""
        run("git", "fetch", "origin", "--tags", self.night.base)
        exclude_night_folder()  # `review` on a clone where `start` never ran
        wt = self.night.state / "wt" / "review"
        open_worktree(wt, self.night.state / "wt", "--detach", f"origin/{self.night.base}")
        return wt

    def review_night(self, wt, note):
        """The night review on the night branch, detached in `wt`: its review.md written,
        led by `note`. Return its findings that hold."""
        ticket = Ticket("night", wt, None, None)
        facts = {"date": self.night.date}
        answer, problem = self.night.runner.run_step(steps.night_review, ticket, facts=facts)
        findings, covered = proved(answer) if problem is None else ([], "")
        text = answer["message"] + covered if problem is None else f"Review stopped: {problem}"
        (self.night.state / "review.md").write_text(note + text)
        fix = self.night.state / "fix.json"
        if fix.exists():
            fix.unlink()  # a re-run's findings replace the last ones
        return findings

    def fix_review(self, wt, findings, setup_error=None):
        """One night fix of what it safely can of the review's findings, on a branch from the
        night branch that ships like a ticket. fix.json says which findings were fixed and which
        are left. The review already ran `setup` in `wt`; if it failed (`setup_error`), the fix
        stops before it starts."""
        fix = {"findings": findings, "status": "running", "left": {}}

        def save(**fields):
            fix.update(fields)
            (self.night.state / "fix.json").write_text(json.dumps(fix, indent=2))

        save()
        try:
            reason = setup_error or self.fix_findings(wt, findings, save)
        except TicketStop as e:  # e.g. the fix agent hit maxBudgetUsd: only the fix stops
            reason = str(e)
        except NightStop as e:
            self.night.stop_night(reason_of(e))
            reason = str(e)
        except Exception as e:  # a failed fix must not lose the night's report
            reason = f"error: {e}"
        if reason:
            save(status="stopped", reason=reason)
            self.night.log(f"REVIEW FIX STOPPED: {reason}")
        else:
            save(status="merged")
            self.night.log("review fix merged")

    def fix_findings(self, wt, findings, save):
        """The night fix on a new branch in `wt`, then its ship. Return a reason the fix
        stopped, or None once its PR merged."""
        branch = f"review-fix/{self.night.date}-{datetime.datetime.now():%H%M%S}"
        # the night review's tidy already undid what its test run rewrote
        run("git", "switch", "-C", branch, cwd=wt)
        tests = merge_protected(*(v.get("protected") for k, v in self.night.tickets.items()))
        before = head(wt)
        self.night.log(f"fixing {len(findings)} review findings on {branch}")
        if tests:
            self.night.files.protected_tests(wt, tests)
        facts = {"date": self.night.date, "base": self.night.base, "findings": findings}
        ticket = Ticket("night", wt, branch, None)
        answer, problem = self.night.runner.run_step(
            steps.night_fix, ticket, tests=tests, facts=facts
        )
        if answer.get("status") == "done":
            save(left={str(x["finding"]): x["why"] for x in answer["left"]})
        if problem:
            return str(problem)
        # "fixed" only where the script sees a change for the finding (#136)
        checked = steps.night_fix.fixed(ticket, before, answer, findings)
        save(verified=checked)
        _, reason = self.ship(
            ticket,
            f"Fixes from the review of {self.night.base}",
            fix_body(self.night.base, findings, answer, checked),
            tests,
            lambda pr: save(pr=pr),
        )
        return reason
