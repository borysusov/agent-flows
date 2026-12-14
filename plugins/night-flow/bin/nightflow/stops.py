"""A stop: how a night, a ticket or a command ends early, each one a Reason: a text with its
kind."""

from .core import ISSUE_GONE, RATE_LIMITED
from .kinds import StopKind


class Stopped(BaseException):
    """The owner pressed Ctrl+C: a ticket's thread ends quietly. Not an Exception, so the
    handlers that stop a ticket or the night on any error don't catch it."""


class NightStop(RuntimeError):
    """Stop the night with this plain reason, e.g. a limit that resets too late."""


class NetworkError(RuntimeError):
    """A gh or git command still failed on the network after its tries (#237): it stops the
    ticket it belongs to, never the night. The CI wait looks again instead, until its CI
    timeout (#290)."""


class GitHubDown(NetworkError):
    """A gh call GitHub didn't answer for the whole outage wait (#447): it stops its ticket as
    github-down, and the CI wait stops looking instead of running out its timeout."""


class GitHubError(RuntimeError):
    """A gh command GitHub refused, not on the network: it stops the ticket it belongs to,
    never the night (#447)."""


class CommandFailed(RuntimeError):
    """A command other than gh that failed for no network reason: its short message (#449),
    and its whole `output` for code that reads the command's answer, such as a rejected push's
    GitHub lines (#487)."""

    def __init__(self, text, output=""):
        super().__init__(text)
        self.output = output


class TicketStop(RuntimeError):
    """Stop only this ticket (or the review, or its fix) with this reason, e.g. an agent run
    that hit maxBudgetUsd: one expensive ticket is not a problem with the night."""


class Reason(str):
    """A stop's text, word for word what is printed and commented, and its kind: a StopKind the
    report files it under, given where the stop happens instead of guessed from its words."""

    def __new__(cls, kind, text):
        if not isinstance(kind, StopKind):  # a plain string could be a typo: name its member
            raise TypeError(f"a stop's kind is a StopKind, not {kind!r}")
        r = super().__new__(cls, text)
        r.kind = kind
        return r


def reason_of(e):
    """The Reason a TicketStop or NightStop carries; plain text files under the catch-all."""
    return as_reason(e.args[0] if e.args else "")


def as_reason(text):
    """`text` as a Reason: one already is; plain text files under the catch-all."""
    return text if isinstance(text, Reason) else Reason(StopKind.STOP, str(text))


def crash(text):
    """An unexpected error's reason: "github" when GitHub's rate limit is in its words."""
    return Reason(StopKind.GITHUB if RATE_LIMITED.search(text) else StopKind.CRASH, text)


def stop_of(exception, stopping=False):
    """The Reason any ending of a ticket, the night's review or its fix stops it with, or None
    once Ctrl+C is `stopping` the night: then an error is its echo, not the ticket's."""
    if stopping:
        return None
    if isinstance(exception, (TicketStop, NightStop)):
        return reason_of(exception)
    if isinstance(exception, NetworkError):  # it outlasted its tries (#237) or its wait (#447)
        return Reason(StopKind.GITHUB_DOWN, f"network error: {exception}")
    if isinstance(exception, GitHubError):  # an issue gone is GitHub's answer, no error (#507)
        kind = StopKind.STOP if ISSUE_GONE.search(str(exception)) else StopKind.GITHUB
        return Reason(kind, f"error: {exception}")
    return crash(f"error: {exception}")
