"""The ways a night, a ticket or a command stops early."""


class Stopped(BaseException):
    """The owner pressed Ctrl+C: a ticket's thread ends quietly. Not an Exception, so the
    handlers that stop a ticket or the night on any error don't catch it."""


class NightStop(RuntimeError):
    """Stop the night with this plain reason, e.g. a limit that resets too late."""


class NetworkError(RuntimeError):
    """A gh or git command still failed on the network after its tries (#237): it stops the
    ticket it belongs to, never the night. The CI wait looks again instead, until its CI
    timeout (#290)."""


class TicketStop(RuntimeError):
    """Stop only this ticket (or the review, or its fix) with this reason, e.g. an agent run
    that hit maxBudgetUsd: one expensive ticket is not a problem with the night."""
