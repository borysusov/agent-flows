"""The steps table: which skill each step's agent runs and its agent's name. No logic."""

import collections

# `skill`: the night-flow skill its agent runs; `name`: the agent's name in the events and the
# report; `findings`: its answer lists findings
Step = collections.namedtuple("Step", "skill name findings")

STEPS = {
    "tests": Step("tests", "test agent", False),
    "code": Step("ticket", "code agent", False),
    "review": Step("ticket-review", "ticket review agent", True),
    "fix": Step("review-fix", "review fix agent", False),
    "ci-fix": Step("ci-fix", "CI fix agent", False),
    "rebase": Step("rebase", "rebase agent", False),
    "night-review": Step("review", "night review agent", True),
    "night-fix": Step("fix", "night fix agent", False),
}
