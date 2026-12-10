"""The night PR: the night branch into the default branch, opened as a draft once the night's
tickets end, its CI taken to green with a CI fix on red; night-flow never merges it (#440)."""

from .. import process
from ..github.issues import signed
from ..kinds import StopKind
from ..report.night_pr_body import night_pr_body
from ..stops import Reason, TicketStop
from ..text import names
from . import ci_wait

__all__ = ["NightPr"]


class NightPr:
    """The night PR, as the glossary's night PR: each method does one thing to it (open it,
    push the night's own commits onto its branch, wait for its CI with a CI fix on red); the
    review flow decides when."""

    def __init__(self, parts, of, merging):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.tickets, self.github = parts.say, parts.tickets, parts.github
        self.folder = parts.folder
        self.of = of  # the night's settings: a NightOf
        self.merging = merging  # a MergeFlow: its CI wait and CI fix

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

    def push(self, wt):
        """Push the night's own new commits in `wt` (the night fix's, a CI fix's) straight onto
        the night branch: a fast-forward, never forced. They are kept in the night's record,
        so the cleanup never takes them for a person's."""
        base = self.of.base
        new = process.run("git", "rev-list", "--reverse", f"origin/{base}..HEAD", cwd=wt).split()
        if not new:
            return
        process.run("git", "push", "origin", f"HEAD:refs/heads/{base}", cwd=wt)
        process.run("git", "fetch", "origin", base, cwd=wt)
        self.tickets.note_night(ownCommits=[*(self.tickets.night.get("ownCommits") or []), *new])

    def to_green(self, ticket, tests, fixes, no_fix=None):
        """Wait for CI on the night PR (`ticket`, the night's, with the PR), never merging it.
        On red, a CI fix on the night branch from `fixes` (a TicketFixes: maxFixTries, the
        tests-changed rule), then a push and another wait; `tests` the test writers' lines no
        fix may change. `no_fix`: why no CI fix can run (a failed setup). Return once green;
        a stop raises a TicketStop."""
        settle = False
        while True:
            result = self.merging.wait_parked(ticket, settle, None, merge=False)
            if isinstance(result, ci_wait.Green):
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
            tests = self.merging.after_wait(ticket, result, tests, fixes)
            self.push(ticket.worktree)
            settle = True
