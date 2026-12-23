"""The steps table: which skill each step's agent runs, its agent's name and the handoff files
it may read. No logic."""

import collections

# `skill`: the night-flow skill its agent runs; `name`: the agent's name in the events and the
# report; `gives`: what its answer has beside every agent's (a field of agent.GIVES, or "");
# `reads`: the handoff files (in .night-flow/) it may read, in the order its brief lists those
# its run has; `leaves`: what git must show after it: NOTHING new, a CLEAN worktree, or a clean one
# with a COMMIT; "" for the test agent, whose files the code agent goes on from
Step = collections.namedtuple("Step", "skill name gives reads leaves")
NOTHING, CLEAN, COMMIT = "nothing new", "clean", "a commit"

SPECS = ("spec.md", "notes.md")  # its spec and prep's notes on it; at the end, of every spec
OWNER_NOTES = "owner-notes.md"  # the ticket's current list of notes for the owner
# what every agent of a ticket reads; the test and code agents also read tonight's tickets
TICKET = ("ticket.md", *SPECS, "review-gate.md", OWNER_NOTES)
END = ("tickets.md", *SPECS, OWNER_NOTES)  # what the night's own agents read
REVIEW = (*TICKET, "diff.patch", "fact-list.md", "checks.md", "review-findings.md", "delta.md")
STEPS = {
    "tests": Step("tests", "test agent", "", (*TICKET, "tonight.md"), ""),
    "code": Step("ticket", "code agent", "checks", (*TICKET, "tonight.md"), CLEAN),
    "review": Step("ticket-review", "ticket review agent", "findings", REVIEW, NOTHING),
    "fix": Step("review-fix", "review fix agent", "left", (*TICKET, "review-findings.md"), CLEAN),
    "ci-fix": Step(
        "ci-fix",
        "CI fix agent",
        "",
        (*TICKET, "ci.log", "review-findings.md", "tickets.md", "findings.md"),
        COMMIT,
    ),
    "rebase": Step("rebase", "rebase agent", "", (*TICKET, "review-findings.md"), CLEAN),
    "night-review": Step("review", "night review agent", "findings", END, NOTHING),
    "night-fix": Step("fix", "night fix agent", "left", ("findings.md", *END), COMMIT),
}
