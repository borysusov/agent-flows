"""How a night, a ticket or a command stops early, and the one stop any ending becomes: a
Reason, its text and its kind."""

from .core import RATE_LIMITED
from .kinds import GAPS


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


class Reason(str):
    """A stop's text, word for word what is printed and commented, and its kind: a GAPS key the
    report files it under, given where the stop happens instead of guessed from its words."""

    def __new__(cls, kind, text):
        r = super().__new__(cls, text)
        # a kind with no gap entry is a typo here (a test checks every one): a live night
        # files it under the catch-all instead of crashing
        r.kind = kind if kind in GAPS else "stop"
        return r


def reason_of(e):
    """The Reason a TicketStop or NightStop carries; plain text files under the catch-all."""
    return as_reason(e.args[0] if e.args else "")


def as_reason(text):
    """`text` as a Reason: one already is; plain text files under the catch-all."""
    return text if isinstance(text, Reason) else Reason("stop", str(text))


def crash(text):
    """An unexpected error's reason: "github" when GitHub's rate limit is in its words."""
    return Reason("github" if RATE_LIMITED.search(text) else "crash", text)


def stop_of(exception, stopping=False):
    """The Reason any ending of a ticket, the night's review or its fix stops it with, or None
    once Ctrl+C is `stopping` the night: then an error is its echo, not the ticket's."""
    if stopping:
        return None
    if isinstance(exception, (TicketStop, NightStop)):
        return reason_of(exception)
    if isinstance(exception, NetworkError):  # it outlasted its tries (#237)
        return Reason("github", f"network error: {exception}")
    return crash(f"error: {exception}")
