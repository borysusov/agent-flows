"""The steps table: which skill each step's agent runs, its agent's name and the handoff files
it may read. No logic."""

import collections

# `skill`: the night-flow skill its agent runs; `name`: the agent's name in the events and the
# report; `findings`: its answer lists findings; `reads`: the handoff files (in .night-flow/)
# it may read, in the order its brief lists those its run has
Step = collections.namedtuple("Step", "skill name findings reads")

TICKET = ("ticket.md", "review-gate.md")  # what every agent of a ticket reads
REVIEW = (*TICKET, "diff.patch", "fact-list.md", "checks.md", "review-findings.md", "delta.md")
STEPS = {
    "tests": Step("tests", "test agent", False, TICKET),
    "code": Step("ticket", "code agent", False, TICKET),
    "review": Step("ticket-review", "ticket review agent", True, REVIEW),
    "fix": Step("review-fix", "review fix agent", False, (*TICKET, "review-findings.md")),
    "ci-fix": Step(
        "ci-fix",
        "CI fix agent",
        False,
        (*TICKET, "ci.log", "review-findings.md", "tickets.md", "findings.md"),
    ),
    "rebase": Step("rebase", "rebase agent", False, (*TICKET, "review-findings.md")),
    "night-review": Step("review", "night review agent", True, ("tickets.md",)),
    "night-fix": Step("fix", "night fix agent", False, ("findings.md", "tickets.md")),
}
