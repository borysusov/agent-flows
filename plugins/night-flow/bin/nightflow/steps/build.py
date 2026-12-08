"""The build step: write and commit one ticket's code, on the test writer's tests."""

from ..agent_step import Brief, done_means_committed, untouched
from ..core import STATUS_SCHEMA

RUN = "build"  # names its run: its run file, its board line, its model
NAME = "implementer"  # how a problem names it
KIND = "question"  # the kind of a stop when its agent says it can't finish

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


# the facts behind its answer: done means it committed code
verify = done_means_committed("no-change", NAME)
