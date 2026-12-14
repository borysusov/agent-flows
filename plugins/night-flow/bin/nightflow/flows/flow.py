"""The flow: the night as a story, from its open to its end report. A ticket's own story is
ticket_flow.py, a branch's way to merged merge_flow.py, the night review's review_flow.py."""

import collections
import os

from ..stops import crash
from ..text import clip
from .merge_flow import MergeFlow
from .night_pr import NightPr
from .review_flow import NIGHT_CI, REVIEWED, ReviewFlow
from .second_try import SecondTry
from .ticket_flow import TicketFlow

__all__ = ["SECOND_TRY_WAIT", "Flow", "FlowParts"]

# seconds all second tries together may wait for GitHub to answer, its tickets together (#463)
SECOND_TRY_WAIT = 1800

# the parts a night's flow is given: its lines (`say`), its `view`, its tickets' records
# (`tickets`), `github`, its `folder`, its `stops`, its `agent_runs`, the `queue`, the
# `ticket_branch`, the ticket `files`, the `cleanup`, the `opener` (NightOpen) and the `end_report`
FlowParts = collections.namedtuple(
    "FlowParts",
    "say view tickets github folder stops agent_runs queue ticket_branch files cleanup opener "
    "end_report",
)


class Flow:
    """The night as a story: open it; take each ticket from its issue to its merged PR
    (TicketFlow, MergeFlow); then the night's review and its fix (ReviewFlow), the cleanup and
    the report. Every decision (stop, one fix try, re-run, merge) is made in these flows.
    Steps and parts only report what they found."""

    def __init__(self, parts, of):
        # each part a field of its own, by name, so a reader sees where each one comes from
        self.say, self.view, self.tickets = parts.say, parts.view, parts.tickets
        self.github = parts.github
        self.agent_runs, self.queue, self.stops = parts.agent_runs, parts.queue, parts.stops
        self.cleanup, self.opener, self.end_report = parts.cleanup, parts.opener, parts.end_report
        self.of = of  # the night's settings: a NightOf
        self.merging = MergeFlow(parts, of)
        self.ticket_flow = TicketFlow(parts, of, self.merging)
        self.night_pr = NightPr(parts, of, self.merging)
        self.review_flow = ReviewFlow(parts, of, self.merging, self.night_pr)
        self.ticket = self.ticket_flow.run  # one ticket, on its queue thread
        self.second_try = SecondTry(parts, self.ticket_flow)
        self.night_review = self.review_flow.run
        self.ended = False  # the end chores started: a crash after runs none twice (#467)

    def run(self):
        """The whole night: open it, run its queue, give the tickets GitHub stopped their
        second try (#447), end it. Return the exit code."""
        snap = self.open_night()
        self.queue.run_queue(snap, self.ticket)
        if not self.stops.reasons:
            # one budget for all second tries: they can't add an hour each (#463)
            with self.github.waits_at_most(SECOND_TRY_WAIT):
                if self.second_try.run():
                    self.queue.run_queue(snap, self.ticket)
        return self.end()

    def landed(self, n, until):
        """Whether ticket `n`, in flight as the night stops, merged on GitHub inside a merge
        call the stop cut short: then it is recorded merged and closed (#504). `until`: the
        clock time its stop waits to, one for every ticket."""
        return self.ticket_flow.landed(n, until)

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
        self.cleanup.clear_kept()  # #482
        self.tickets.note_night(keptWork=self.opener.kept_work())  # #448
        self.opener.known_failures()
        self.say.log(
            f"queue: {snap['tickets']}, cap {self.of.cap}, model {self.of.cfg['model']}",
            not self.view.live,
        )
        return snap

    def end(self, review=True):
        """The night's end: its review, fix and night PR if any ticket merged, the cleanup,
        the night PR's description, then the report. Each end chore that fails is logged and
        the next one goes on, so the night always ends with its report (#467). One an earlier
        start of this night finished, before a stop cut its end short, doesn't run again: the
        review is paid for once (#504). Return the exit code."""
        if review and self.tickets.numbers("merged") and not self.tickets.ended(NIGHT_CI):
            if self.tickets.ended(REVIEWED):
                self.review_flow.resume_ci()
            else:
                self.night_review()
        self.ended = True  # a crash from here on runs no end chore twice (#467)
        for name, chore in (
            ("clean stopped", self.cleanup.clean_stopped),
            ("clear worktrees", self.cleanup.clear_worktrees),
            ("clear labels", lambda: self.cleanup.clear_labels(self.opener.snap)),
            ("person commits", self.cleanup.person_commits),
            ("clear tmp", self.agent_runs.clear_tmp),
            ("branch state", lambda: self.end_report.branch_state(self.tickets)),
            ("describe", lambda: self.end_report.describe(self.tickets)),
        ):
            if not self.tickets.ended(name):
                self.chore(name, chore)
        return self.end_report.write(self.tickets, self.stops)

    def chore(self, name, do):
        """The end chore `name`, `do()`: one that fails is logged with its error, and the end
        goes on; one that finished is recorded, for a resumed night (#504). Ctrl+C still stops
        the night."""
        try:
            do()
        except Exception as e:  # any failure, GitHub's or a surprise: logged, never the end's end
            reason = crash(f"an end chore failed: {clip(str(e))}")
            self.say.log(reason, kind=reason.kind)
            return
        if not self.stops.stopping():  # a crash's end: its report ends the night
            self.tickets.end_done(name)
