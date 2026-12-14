"""A night's stops as they happen, at every level: a ticket, the whole night, Ctrl+C."""

from ..core import STOP_LABEL
from ..folder.tickets import BY_YOU
from ..github.issues import signed
from ..stops import as_reason
from ..text import cut


class NightStops:
    """A night's stops as they happen. `reasons`: the night-level stops of this start (once
    non-empty, no new ticket starts); `ctrl_c`: Ctrl+C or a crash is stopping the night, so no
    new agent starts. A ticket's stop goes to its record, its issue and night.log."""

    def __init__(self, say, tickets, github, base, lock):
        self.say, self.tickets, self.github, self.base, self.lock = say, tickets, github, base, lock
        self.reasons = []
        self.ctrl_c = False
        # what a stop from the terminal gives what it cuts off: BY_YOU, or CLOSED after a
        # hang-up (#504), set as it stops the night
        self.terminal_stop = BY_YOU

    def stopping(self):
        """Whether Ctrl+C (or a crash) is stopping the night: a setup command stops too."""
        return self.ctrl_c

    def stop_ticket(self, n, reason, comment=None):
        """A problem with one ticket: stop that ticket, the rest of the night goes on.
        Tickets it blocks stay blocked, because it stays open. `reason` is a Reason: its kind
        goes to results.json next to the text; plain text files under the catch-all."""
        reason = as_reason(reason)
        if not self.tickets.stopped(n, reason):  # stopped by you, or merged, already
            self.say.log(f"#{n} would stop now ({cut(reason, 100)}), but it already ended")
            return
        self.say.events.stopped(n, reason)
        self.github.try_gh(
            "issue",
            "comment",
            str(n),
            "--body",
            signed(
                comment
                or f"night-flow stopped on this ticket ({self.base}); the rest of the night "
                f"went on:\n\n{reason}"
            ),
            safe_to_repeat=False,
        )
        self.github.try_gh("issue", "edit", str(n), "--add-label", STOP_LABEL)

    def stop_night(self, reason, n=None):
        """A problem with the whole night (setup, claude -p itself, new issues): start no new
        tickets. `reason` is a Reason; plain text files under the catch-all."""
        reason = as_reason(reason)
        with self.lock:
            self.reasons.append(reason)
        if n:
            self.stop_ticket(
                n, reason, f"night-flow stopped the night ({self.base}) on this ticket:\n\n{reason}"
            )
        self.tickets.stop_night(reason)
        self.say.events.night_stopped(reason)
