"""The build step: write and commit one ticket's code, on the test writer's tests."""

from .. import process
from ..agent_step import done_means_committed, untouched
from ..brief import Brief
from ..core import STATUS_SCHEMA
from ..kinds import StopKind
from ..stops import Reason

RUN = "build"  # names its run: its run file, its board line, its model
NAME = "implementer"  # how a problem names it
KIND = StopKind.QUESTION  # the kind of a stop when its agent says it can't finish

# its answer: a status and a message, and maybe why the ticket is only partly done: its PR then
# closes nothing and the issue stays open after the merge (#251)
SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {**STATUS_SCHEMA["properties"], "partial": {"type": "string"}},
}

DONE = ("done",)  # the statuses that say its job is done; any other is the agent stopping

tidy = untouched  # nothing to put back after its agent, before the checks


def brief(ticket):
    """The `ticket`'s implementer runs its skill on the ticket files the script already wrote."""
    return Brief(skill="ticket", line="", handoffs={})


committed = done_means_committed(StopKind.NO_CHANGE, NAME)


def verify(ticket, before, answer):
    """The facts behind its answer: done means it committed code, and its commits change a
    file. Commits that undo each other leave an empty diff: nothing for the ticket review to
    read, so the ticket stops here, before it (#322)."""
    problem = committed(ticket, before, answer)
    if problem:
        return problem
    if process.try_run("git", "diff", "--quiet", before, "HEAD", cwd=ticket.worktree).returncode:
        return None
    return Reason(StopKind.NO_CHANGE, f"the {NAME} said done but its commits change no file")
