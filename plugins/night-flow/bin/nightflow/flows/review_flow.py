"""The night review's flow: review the whole night branch, one night fix of what it found
taken to merged like a ticket's, then the night PR and its CI to green (#440)."""

import datetime

from .. import process
from ..agent import steps
from ..agent.agent_step import Ticket, made_commits
from ..agent.findings import fixed
from ..core import NIGHT_START_REFS, night_start_tag
from ..folder.tickets import TERMINAL_STOPS
from ..git import worktrees
from ..git.protected_lines import merge_protected
from ..git.worktrees import exclude_worktree_extras, head, open_worktree
from ..github.issues import quiet
from ..kinds import StopKind
from ..report.report import fix_body, proved
from ..stops import NightStop, Reason, TicketStop, stop_of
from .fix_budget import TicketFixes
from .merge_flow import PrDraft
from .ticket_flow import kept_findings, resolve_follow_ups, run_setup

__all__ = ["NIGHT_CI", "REVIEWED", "ReviewFlow", "read_only_note"]

# the night's end chores this flow records once done (#504): the review and its fix, then the
# night PR's CI
REVIEWED, NIGHT_CI = "review", "night CI"


def read_only_note(setup_failed):
    """review.md's first line when `setup` failed (`setup_failed`) and the review only read."""
    return f"The review read the code without running the tests: {setup_failed}\n\n"


class ReviewFlow:
    """The night's review and its fix, once the night's tickets ended: neither stopping loses
    the night's report."""

    def __init__(self, parts, of, merging, night_pr):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.folder, self.stops = parts.folder, parts.stops
        self.agent_runs, self.files = parts.agent_runs, parts.files
        self.of = of  # the night's settings: a NightOf
        self.merging = merging  # a MergeFlow: the night fix's branch to merged
        self.night_pr = night_pr  # a NightPr: the night branch into the default branch

    def run(self):
        """Review the whole night branch while the owner sleeps, fix what it found through its
        own PR into the night branch, then the night PR and its CI (#440); the report and the
        PR show it all in the morning. Neither stopping loses the night's report. Each one
        that finishes is recorded as an end chore done (#504)."""
        with self.view.owner("night"):
            self.agent_runs.open_tmp("night")
            wt = None
            try:
                self.view.doing("setting up the review")
                wt = self.open_night_worktree()  # closed below, even if its setup runs over
                setup_error = self.review_and_fix(wt)
                if not self.stops.stopping():  # a resumed night goes on from its night PR
                    self.tickets.note_night(reviewSetup=setup_error)
                    self.tickets.end_done(REVIEWED)
                self.night_ci(setup_error)
            except RuntimeError as e:  # a failed review must not lose the night's report
                self.say.log(f"review failed: {e}", kind=StopKind.REVIEW_RUN)
            finally:
                if wt:
                    worktrees.close_worktree(wt, self.folder.worktrees)
                self.agent_runs.close_tmp("night")

    def resume_ci(self):
        """The night PR and its CI, once more: a stop cut them off after the review and its
        fix were done, which don't run again (#504)."""
        with self.view.owner("night"):
            self.agent_runs.open_tmp("night")
            try:
                self.night_ci(self.tickets.night.get("reviewSetup"))
            finally:
                self.agent_runs.close_tmp("night")

    def review_and_fix(self, wt):
        """The night review in `wt`, then one night fix of its findings. Return why `setup`
        failed, or None; a stop of either is recorded, not raised."""
        note, setup_error = "", None
        try:
            setup_error = self.open_review(wt)
            if setup_error:
                self.say.log(
                    f"review: {setup_error}; reviewing by reading only", kind=StopKind.REVIEW_RUN
                )
                note = read_only_note(setup_error)
            self.say.events.reviewing(self.of.base, len(self.tickets.numbers("merged")))
            self.night_start(wt)
            found = self.review_night(wt, note, setup_error)
            findings = kept_findings(self.say, wt, found, "night review")
            if findings:
                self.fix_review(wt, findings, setup_error)
        # the cap, a usage limit that resets too late, a setup that ran over
        except (TicketStop, NightStop) as e:
            self.review_stop(e, note)
        except RuntimeError as e:  # a failed review must not lose the night's report
            self.say.log(f"review failed: {e}", kind=StopKind.REVIEW_RUN)
        return setup_error

    def night_ci(self, setup_error=None):
        """The night PR, opened (or the open one found) once the review's fix merged into the
        night branch, so its CI runs once; then that CI to green, each CI fix on red through a
        PR of its own into the night branch, on the night's own fix budget (none when `setup`
        failed: `setup_error`). A stop leaves the PR open, a draft, with why in the night's
        record. Not after Ctrl+C."""
        if self.stops.stopping():
            return
        url = None
        try:
            url = self.night_pr.open()
            ticket = Ticket("night", None, self.of.base, url, night_start_tag(self.of.date))
            fixes = TicketFixes.of(self.of.cfg)
            self.night_pr.to_green(ticket, self.protected(), fixes, setup_error)
        except Exception as e:  # a stopped CI must not lose the night's report
            reason = self.night_stop_of(e)
            self.tickets.note_night(nightPr={"url": url, "stopped": reason})
            self.say.log(f"night PR CI stopped: {reason}", kind=reason.kind)
        else:
            self.tickets.note_night(nightPr={"url": url, "green": True})
            self.say.log(f"night PR {url}: CI green")
        if not self.stops.stopping():
            self.tickets.end_done(NIGHT_CI)

    def protected(self):
        """The test writers' lines of the night's tickets: no night fix or CI fix changes one."""
        return merge_protected(*(v.get("protected") for _, v in self.tickets.items()))

    def open_review(self, wt):
        """The night review's worktree `wt` with its handoff files and `setup` run: the review
        runs the fast checks (lint, types, unit tests), so it needs the dependencies. Return why
        setup failed, or None. A setup that runs over raises a TicketStop."""
        self.files.night_review(wt, self.tickets.numbers("merged"))
        return run_setup(wt, self.of, self.view, self.agent_runs, self.stops)

    def review_stop(self, e, note):
        """The night's review stopped on `e`: its review.md, led by `note`, says why."""
        reason = self.night_stop_of(e)
        self.folder.review_stopped(note, reason)
        if reason in TERMINAL_STOPS:  # untagged, as the night's own stop: a kind is a gap
            self.say.log(f"review {reason}")
        else:
            self.say.log(f"review stopped: {reason}", kind=StopKind.REVIEW_RUN)

    def night_stop_of(self, e):
        """The Reason the night's review or its fix stops on `e`; a NightStop stops the night
        too. While Ctrl+C or a hang-up stops the night, `e` is its echo: the terminal's stop
        (#504)."""
        reason = stop_of(e, self.stops.stopping())
        if reason is None:
            return Reason(StopKind.STOP, self.stops.terminal_stop)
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

    def review_night(self, wt, note, setup_failed=None):
        """The night review on the night branch, detached in `wt`, told why `setup` failed, if
        it did (`setup_failed`): its review.md written, led by `note`. Return its findings that
        hold."""
        ticket = Ticket("night", wt, None, None)
        facts = {"date": self.of.date, "setup_failed": setup_failed or ""}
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
        night branch, taken to merged like a ticket's. fix.json says which findings were fixed
        and which are left. The review already ran `setup` in `wt`; if it failed
        (`setup_error`), the fix stops before it starts."""
        fix = {"findings": findings, "status": "running", "left": {}}

        def save(**fields):
            fix.update(fields)
            self.folder.write_fix(fix)

        save()
        reason, left = setup_error, None
        if not reason:
            try:
                left = self.fix_findings(wt, findings, save)
            except Exception as e:  # a failed fix must not lose the night's report
                # e.g. the fix agent hit maxBudgetUsd, or its PR's CI stayed red: only the fix stops
                reason = self.night_stop_of(e)
        if reason in TERMINAL_STOPS:  # untagged, no kind: the terminal's stop, not a gap
            save(status="stopped", reason=str(reason))
            self.say.log(f"review fix {reason}")
        elif reason:
            save(status="stopped", reason=reason, kind=reason.kind)
            self.say.log(f"REVIEW FIX STOPPED: {reason}")
        elif left:  # no kind: night-flow did its job, the owner decides (#512)
            save(status="left", reason=left)
            self.say.log(f"review fix left to the owner: {left}")
        else:
            save(status="merged")
            resolve_follow_ups(self.tickets, self.folder, "night")
            self.say.events.fix_merged()

    def fix_findings(self, wt, findings, save):
        """The night fix on a new branch in `wt`, then taken to merged. Return None once its PR
        merged, or why it left every finding to the owner with no commit: nothing to merge
        (#512). A stop raises a TicketStop."""
        branch = f"review-fix/{self.of.date}-{datetime.datetime.now():%H%M%S}"
        # the night review's tidy already undid what its test run rewrote
        process.run("git", "switch", "-C", branch, cwd=wt)
        tests = self.protected()
        before = head(wt)
        self.say.events.fixing(len(findings), branch)
        if tests:
            self.files.protected_tests(wt, tests)
        facts = {"date": self.of.date, "base": self.of.base, "findings": findings}
        ticket = Ticket("night", wt, branch, None, night_start_tag(self.of.date))
        answer, problem = self.agent_runs.step(steps.night_fix, ticket, tests=tests, facts=facts)
        if answer.get("status") == "done":
            left = {str(x["finding"]): x["why"] for x in answer["left"]}
            save(left=left, danger=str(answer.get("danger") or "").strip())
        problem = problem or steps.night_fix.left_all(ticket, before, answer, findings)
        if problem:
            raise TicketStop(problem)
        if not made_commits(ticket, before):  # every finding left to the owner: no PR
            return steps.night_fix.owner_reason(answer)
        # "fixed" only where the script sees a change for the finding (#136)
        checked = fixed(ticket, before, answer, findings)
        save(verified=checked)
        draft = PrDraft(
            f"Fixes from the review of {self.of.base}",
            quiet(fix_body(self.of.base, findings, answer, checked)),  # #484 L7
            lambda pr: save(pr=pr),
        )
        # a budget of its own, like a ticket's, on the night's settings
        self.merging.run(ticket, draft, tests, TicketFixes.of(self.of.cfg))
        return None
