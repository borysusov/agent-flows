"""The night PR: the night branch into the default branch, opened as a draft once the night's
tickets end, its CI taken to green with each CI fix on red through a PR of its own into the
night branch; night-flow never merges it, nor pushes to the night branch (#440)."""

import datetime

from .. import process
from ..git.worktrees import open_worktree
from ..github.issues import signed
from ..kinds import StopKind
from ..report.night_pr_body import night_pr_body
from ..stops import Reason, TicketStop
from ..text import names
from . import ci_wait
from .merge_flow import PrDraft
from .ticket_flow import run_setup

__all__ = ["NightPr"]


class NightPr:
    """The night PR, as the glossary's night PR: each method does one thing to it (open it,
    wait for its CI with a CI fix on red); the review flow decides when."""

    def __init__(self, parts, of, merging):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.github, self.folder, self.stops = parts.github, parts.folder, parts.stops
        self.agent_runs = parts.agent_runs
        self.of = of  # the night's settings: a NightOf
        self.merging = merging  # a MergeFlow: its CI wait, a CI fix and its PR to merged

    def open(self):
        """The night PR: the one an earlier start of this night opened, if it is still open,
        else a new draft. Recorded in the night's record; return its URL."""
        base, default = self.of.base, self.of.default
        found = self.github.json(
            "pr",
            "list",
            "--head",
            base,
            "--base",
            default,
            "--state",
            "open",
            "--json",
            "url",
            "--limit",
            "1",
        )
        if found:
            url = found[0]["url"]
        else:
            url = self.github.gh(
                "pr",
                "create",
                "--draft",
                "--base",
                default,
                "--head",
                base,
                "--title",
                f"night-flow: the night of {self.of.date}",
                "--body",
                signed(night_pr_body(self.folder.path)),  # written again as the night ends
                safe_to_repeat=False,
            )
        self.tickets.note_night(nightPr={"url": url})
        self.say.log(f"night PR {url}")
        return url

    def to_green(self, ticket, tests, fixes, no_fix=None):
        """Wait for CI on the night PR (`ticket`, the night's, with the PR), never merging it.
        On red, a CI fix through a PR of its own into the night branch (fix_through_pr), on
        `fixes` (a TicketFixes: maxFixTries, the tests-changed rule), then another wait; `tests`
        the test writers' lines no fix may change. `no_fix`: why no CI fix can run (a failed
        setup). Return once green, or merged by hand; a stop raises a TicketStop."""
        settle = False
        while True:
            result = self.merging.wait_parked(ticket, settle, None, merge=False)
            if isinstance(result, (ci_wait.Green, ci_wait.Merged)):
                return
            if isinstance(result, ci_wait.Conflict):
                raise TicketStop(
                    Reason(
                        StopKind.REBASE,
                        f"{ticket.pr} conflicts with {self.of.default}: "
                        "/night-flow:morning helps rebase it",
                    )
                )
            if isinstance(result, ci_wait.Red) and no_fix:
                raise TicketStop(
                    Reason(StopKind.CI, f"CI red ({names(result.failed)}); no CI fix: {no_fix}")
                )
            self.fix_through_pr(ticket, result, tests, fixes)
            settle = True

    def fix_through_pr(self, ticket, result, tests, fixes):
        """The night PR's CI is red (`result`): one CI fix on a review-fix branch from the night
        branch, in a worktree of its own with `setup` run, then its PR into the night branch
        taken to merged like the night fix's. A stop raises a TicketStop."""
        base = self.of.base
        branch = f"review-fix/{self.of.date}-ci-{datetime.datetime.now():%H%M%S}"
        wt = self.folder.worktree("ci-fix")
        process.run("git", "fetch", "origin", base)
        open_worktree(wt, self.folder.worktrees, "-B", branch, f"origin/{base}")
        problem = run_setup(wt, self.of, self.view, self.agent_runs, self.stops)
        if problem:
            raise TicketStop(Reason(problem.kind, f"the CI fix for {ticket.pr}: {problem}"))
        fix = ticket._replace(worktree=wt, branch=branch)
        tests = self.merging.after_wait(fix, result, tests, fixes)  # a stop raises
        draft = PrDraft(
            f"CI fix for {ticket.pr}",
            f"CI was red on {ticket.pr}, the night's PR into {self.of.default}: this fixes it.\n\n"
            f"Opened by night-flow for {base}.",
            lambda pr: self.say.log(f"night PR CI fix {pr}"),
        )
        self.merging.run(fix._replace(pr=None), draft, tests, fixes)
