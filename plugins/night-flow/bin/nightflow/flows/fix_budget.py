"""A ticket's fix tries: its FixBudget, what it carries between them (TicketFixes), and how many
agent runs maxFixTries allows a ticket and the night."""

import collections
import dataclasses

__all__ = ["FixBudget", "TicketFixes", "night_runs", "ticket_runs"]


def night_runs(tries):
    """The most agent runs the night's own steps take with maxFixTries `tries`, once a night:
    its review and its fix, then taking the fix to merged, with a FixBudget of its own like a
    ticket's: twice `tries` CI fix or rebase runs (#295). Return (the count, the words for
    them)."""
    if not tries:
        return 2, "the night's review and its fix"
    return 2 + 2 * tries, f"the night's review, its fix and {2 * tries} CI fix or rebase runs"


def ticket_runs(tries):
    """The most agent runs one ticket takes with maxFixTries `tries`, and what they are: its
    test writer, build and review, and on a test-wrong the test writer's one answer and a
    second build (#373; after a CI fix's test-wrong, no second build runs: #359); with fix
    tries, one review fix and its re-review, then the FixBudget's CI fix and rebase runs,
    twice `tries` in all (#295)."""
    runs = [
        "test writer",
        "build",
        "review",
        "on a test-wrong the test writer's answer and a rebuild",
    ]
    if tries:
        runs += ["review fix", "its re-review", f"{2 * tries} CI fix or rebase runs"]
    return 7 + 2 * tries if tries else 5, runs


class FixBudget:
    """One ticket's fix tries: `per` for each problem (ci, rebase: maxFixTries), and `total`
    fix-agent runs in all (twice maxFixTries). A clean rebase for a conflict counts against the
    rebase tries, not the total: no agent ran. The ticket review's one fix try is outside it."""

    def __init__(self, per, total):
        self.per, self.total = per, total
        self.used = collections.Counter()
        self.agents = 0

    def take(self, problem, agent=True):
        """Use one try for `problem`. Return None, or why not: the limit it hit, for a reason."""
        if self.used[problem] >= self.per:
            return f"after {self.per} {'tries' if problem == 'rebase' else 'fix tries'}"
        if agent and self.agents >= self.total:
            return f"after the ticket's {self.total} fix runs (twice maxFixTries)"
        self.used[problem] += 1
        self.agents += agent
        return None

    def give_back(self, problem):
        """Give back the try just taken for `problem`: its agent changed nothing, so the
        problem is still untried. Its run still counts against the total."""
        self.used[problem] -= 1

    def attempt(self, problem):
        """The try just taken, for the board: "1/2"."""
        return f"{self.used[problem]}/{self.per}"


@dataclasses.dataclass
class TicketFixes:
    """What one ticket (or the night fix) carries from its start to its merge, between its fix
    tries: its settings (`cfg`, its labels' model too), its FixBudget, and the first test-wrong
    with the test writer's answer to it (`test_answer`, "" until then: one per ticket)."""

    cfg: dict
    budget: FixBudget
    test_answer: str = ""

    @classmethod
    def of(cls, cfg):
        """A ticket's, on its settings `cfg`: maxFixTries per problem, twice that in all."""
        tries = cfg["maxFixTries"]
        return cls(cfg, FixBudget(tries, 2 * tries))
