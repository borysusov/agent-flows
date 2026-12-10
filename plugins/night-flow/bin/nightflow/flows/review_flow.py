"""The night review's flow: review the whole night branch, one night fix of what it found
committed straight onto it, then the night PR's CI to green (#440)."""

from .. import process
from ..agent import steps
from ..agent.agent_step import Ticket
from ..agent.findings import fixed
from ..core import NIGHT_START_REFS, night_start_tag
from ..folder.tickets import BY_YOU
from ..git import worktrees
from ..git.protected_lines import merge_protected
from ..git.worktrees import exclude_worktree_extras, head, open_worktree
from ..kinds import StopKind
from ..report.report import proved
from ..stops import NightStop, Reason, TicketStop, stop_of
from .fix_budget import TicketFixes
from .ticket_flow import kept_findings, resolve_follow_ups, run_setup

__all__ = ["ReviewFlow", "read_only_note"]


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
        self.merging = merging  # a MergeFlow: the night PR's CI wait and CI fix
        self.night_pr = night_pr  # a NightPr: the night branch into the default branch

    def run(self):
        """Review the whole night branch while the owner sleeps, fix what it found straight on
        the night branch, then the night PR and its CI (#440); the report and the PR show it
        all in the morning. Neither stopping loses the night's report."""
        with self.view.owner("night"):
            self.agent_runs.open_tmp("night")
            wt = None
            try:
                self.view.doing("setting up the review")
                wt = self.open_night_worktree()  # closed below, even if its setup runs over
                setup_error = self.review_and_fix(wt)
                self.night_ci(wt, setup_error)
            except RuntimeError as e:  # a failed review must not lose the night's report
                self.say.log(f"review failed: {e}", kind=StopKind.REVIEW_RUN)
            finally:
                if wt:
                    worktrees.close_worktree(wt, self.folder.worktrees)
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

    def night_ci(self, wt, setup_error=None):
        """The night PR, opened (or the open one found) once the review's fix is on the night
        branch, so its CI runs once; then that CI to green, with a CI fix in `wt` on red, as a
        ticket's, on the night's own fix budget (none when `setup` failed: `setup_error`). A
        stop leaves the PR open, a draft, with why in the night's record. Not after Ctrl+C."""
        if self.stops.stopping():
            return
        url = None
        try:
            url = self.night_pr.open()
            # its CI fixes start from what was pushed: never a stopped fix's commits
            process.run("git", "fetch", "origin", self.of.base, cwd=wt)
            process.run("git", "reset", "-q", "--hard", f"origin/{self.of.base}", cwd=wt)
            ticket = Ticket("night", wt, self.of.base, url, night_start_tag(self.of.date))
            fixes = TicketFixes.of(self.of.cfg)
            self.night_pr.to_green(ticket, self.protected(), fixes, setup_error)
        except Exception as e:  # a stopped CI must not lose the night's report
            reason = self.night_stop_of(e)
            self.tickets.note_night(nightPr={"url": url, "stopped": reason})
            self.say.log(f"night PR CI stopped: {reason}", kind=reason.kind)
            return
        self.tickets.note_night(nightPr={"url": url, "green": True})
        self.say.log(f"night PR {url}: CI green")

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
        """One night fix of what it safely can of the review's findings, its commits pushed
        straight onto the night branch (#440). fix.json says which findings were fixed and
        which are left. The review already ran `setup` in `wt`; if it failed (`setup_error`),
        the fix stops before it starts."""
        fix = {"findings": findings, "status": "running", "left": {}}

        def save(**fields):
            fix.update(fields)
            self.folder.write_fix(fix)

        save()
        reason = setup_error
        if not reason:
            try:
                self.fix_findings(wt, findings, save)
            except Exception as e:  # a failed fix must not lose the night's report
                # e.g. the fix agent hit maxBudgetUsd, or the push failed: only the fix stops
                reason = self.night_stop_of(e)
        if reason == BY_YOU:  # untagged, no kind: Ctrl+C is the owner's, not a gap
            save(status="stopped", reason=BY_YOU)
            self.say.log(f"review fix {BY_YOU}")
        elif reason:
            save(status="stopped", reason=reason, kind=reason.kind)
            self.say.log(f"REVIEW FIX STOPPED: {reason}")
        else:
            save(status="committed")
            resolve_follow_ups(self.tickets, self.folder, "night")
            self.say.events.fix_committed()

    def fix_findings(self, wt, findings, save):
        """The night fix in `wt`, on the night branch, then its commits pushed onto it. Return
        once pushed; a stop raises a TicketStop."""
        # the night review's tidy already undid what its test run rewrote
        tests = self.protected()
        before = head(wt)
        self.say.events.fixing(len(findings), self.of.base)
        if tests:
            self.files.protected_tests(wt, tests)
        facts = {"date": self.of.date, "base": self.of.base, "findings": findings}
        ticket = Ticket("night", wt, self.of.base, None, night_start_tag(self.of.date))
        answer, problem = self.agent_runs.step(steps.night_fix, ticket, tests=tests, facts=facts)
        if answer.get("status") == "done":
            left = {str(x["finding"]): x["why"] for x in answer["left"]}
            save(left=left, danger=str(answer.get("danger") or "").strip())
        if problem:
            raise TicketStop(problem)
        # "fixed" only where the script sees a change for the finding (#136)
        save(verified=fixed(ticket, before, answer, findings))
        self.night_pr.push(wt)
