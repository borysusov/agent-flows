"""The steps table: which skill each step's agent runs, its agent's name and the handoff files
it may read. No logic."""

import collections

# `skill`: the night-flow skill its agent runs; `name`: the agent's name in the events and the
# report; `gives`: what its answer has beside every agent's (a field of agent.GIVES, or "");
# `reads`: the handoff files (in .night-flow/) it may read, in the order its brief lists those
# its run has
Step = collections.namedtuple("Step", "skill name gives reads")

SPECS = ("spec.md", "notes.md")  # its spec and prep's notes on it; at the end, of every spec
OWNER_NOTES = "owner-notes.md"  # the ticket's current list of notes for the owner
# what every agent of a ticket reads; the test and code agents also read tonight's tickets
TICKET = ("ticket.md", *SPECS, "review-gate.md", OWNER_NOTES)
REVIEW = (*TICKET, "diff.patch", "fact-list.md", "checks.md", "review-findings.md", "delta.md")
STEPS = {
    "tests": Step("tests", "test agent", "", (*TICKET, "tonight.md")),
    "code": Step("ticket", "code agent", "checks", (*TICKET, "tonight.md")),
    "review": Step("ticket-review", "ticket review agent", "findings", REVIEW),
    "fix": Step("review-fix", "review fix agent", "left", (*TICKET, "review-findings.md")),
    "ci-fix": Step(
        "ci-fix",
        "CI fix agent",
        "",
        (*TICKET, "ci.log", "review-findings.md", "tickets.md", "findings.md"),
    ),
    "rebase": Step("rebase", "rebase agent", "", (*TICKET, "review-findings.md")),
    "night-review": Step("review", "night review agent", "findings", ("tickets.md", *SPECS)),
    "night-fix": Step("fix", "night fix agent", "left", ("findings.md", "tickets.md", *SPECS)),
}
