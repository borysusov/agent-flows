"""The kinds a stop or gap is filed under: each with its gap, how to check it."""

import collections
import enum

# -- gaps: what the night shows about night-flow itself ------------------------
# Found by the script from the night's own files, never by an agent: each kind has one way
# to check it and a ticket title to propose. The owner files the ones they want.
Gap = collections.namedtuple("Gap", "what check title")  # what happened, a check, a ticket


class StopKind(str, enum.Enum):
    """A kind a stop or a gap is filed under, by name: a typo is no member, so it fails where
    it is written instead of filing quietly under the catch-all. It reads as its plain name
    ("slow-ci") in night.log, results.json and the report."""

    UNFINISHED = "unfinished"
    CRASH = "crash"
    GITHUB = "github"
    GITHUB_DOWN = "github-down"
    USAGE = "usage"
    NEW_ISSUES = "new-issues"
    SETUP = "setup"
    WORKTREE = "worktree"
    QUESTION = "question"
    CI = "ci"
    REBASE = "rebase"
    UNMERGED = "unmerged"
    PUSH_REJECTED = "push-rejected"
    NO_CI = "no-ci"
    SLOW_CI = "slow-ci"
    AGENT_ERROR = "agent-error"
    BUDGET = "budget"
    REVIEW = "review"
    CLAIM = "claim"
    TESTS_CHANGED = "tests-changed"
    TEST_WRONG = "test-wrong"
    TEST_GUARD = "test-guard"
    NO_CHANGE = "no-change"
    CLOSED = "closed"
    CHANGED_BY_PERSON = "changed-by-person"
    EDITED = "edited"
    DENIED = "denied"
    REVIEW_RUN = "review-run"
    CONFIG = "config"
    NOT_STARTED = "not-started"
    OUTLIER = "outlier"
    STOP = "stop"

    def __str__(self):
        return self.value

    __format__ = str.__format__


GAPS = {  # StopKind -> Gap, in the order the report lists them
    StopKind.UNFINISHED: Gap(
        "The night ended with a ticket still running",
        "Read the last lines of night.log: a night killed by sleep, a closed terminal or a crash "
        "outside the queue loop leaves no NIGHT STOPPED line.",
        "night-flow: a night that dies mid-way says why in the report",
    ),
    StopKind.CRASH: Gap(
        "An unexpected error stopped the night",
        "Find the traceback in night.log and write a test that raises the same error from fake "
        "state.",
        "night-flow: handle the error that stopped the night",
    ),
    StopKind.GITHUB: Gap(
        "GitHub's rate limit or errors stopped or slowed the night",
        "Run `gh api rate_limit` at the start and the end of the next night of the same size: "
        "the drop is the night's GitHub calls.",
        "night-flow: fewer GitHub calls per night",
    ),
    StopKind.GITHUB_DOWN: Gap(
        "GitHub or the network didn't answer for a while",
        "Find the `GitHub isn't answering` note in night.log and compare its time with "
        "githubstatus.com's history: a stop after an hour of waiting got one second try.",
        "night-flow: tickets GitHub's outages stop",
    ),
    StopKind.USAGE: Gap(
        "A usage limit stopped or paused the night",
        "Add up the agent runs and their cost before the first limit line in night.log and "
        "compare with what the subscription allows in five hours.",
        "night-flow: fit a night into the subscription's usage limit",
    ),
    StopKind.NEW_ISSUES: Gap(
        "New issues stopped the night",
        "Open each new issue: if a bot or a template made it, it need not stop the night.",
        "night-flow: decide which new issues stop a night",
    ),
    StopKind.SETUP: Gap(
        "The repo's setup failed",
        "Run the config's `setup` in a fresh worktree of the night branch.",
        "night-flow: check `setup` before the first ticket starts",
    ),
    StopKind.WORKTREE: Gap(
        "A ticket's worktree didn't open",
        "Run `git worktree list` in the checkout: a worktree with uncommitted changes, or one "
        "outside night-flow's folders, that has the ticket's branch checked out keeps it from "
        "opening. Commit or discard its changes, or remove it.",
        "night-flow: tickets whose worktree won't open",
    ),
    StopKind.QUESTION: Gap(
        "Prep let through a ticket that stopped on a question or a blocker",
        "Run /night-flow:prep on this ticket alone: if it doesn't ask what the agent asked, "
        "prep's checks miss it.",
        "night-flow prep: ask the questions that stop tickets at night",
    ),
    StopKind.CI: Gap(
        "CI went red on a PR",
        "Run the failed check's command on the branch (`gh run view <id> --log-failed` shows it): "
        "if the agent's own checks pass there, they don't run what CI runs.",
        "night-flow: the agent's checks miss what CI catches",
    ),
    StopKind.REBASE: Gap(
        "Tickets conflicted on the night branch",
        "`gh pr diff <pr> --name-only` for the tickets that ran side by side: shared files mean "
        "prep's lanes should have kept them apart.",
        "night-flow prep: put tickets that change the same files in one lane",
    ),
    StopKind.UNMERGED: Gap(
        "GitHub refused to merge a green PR",
        "Read GitHub's answer in the night.log line, then `gh pr view <pr> --json "
        "mergeStateStatus` and the repo's rules for night/**: a review or an up-to-date branch?",
        "night-flow: green PRs GitHub won't merge",
    ),
    StopKind.PUSH_REJECTED: Gap(
        "GitHub rejected a ticket's push",
        "Read GitHub's answer in the stop, then the repo's rulesets for ticket/** and "
        "review-fix/** (Settings → Rules): one that blocks creating a branch, force pushes or "
        "unsigned commits rejects the night's pushes. `night-flow check` names those it can read.",
        "night-flow: ticket pushes GitHub's rules reject",
    ),
    StopKind.NO_CI: Gap(
        "A PR got no CI checks",
        "Read the triggers in .github/workflows: does `pull_request` run for PRs into night/**, "
        "or `push` for ticket/** branches, with no `paths` filter that skips the change? "
        "Without a check the ticket stops.",
        "night-flow: PRs into night branches get no CI",
    ),
    StopKind.SLOW_CI: Gap(
        "CI took longer than the night waits",
        "Compare the PR's check run times on GitHub with the 60 minutes the script waits.",
        "night-flow: what to do with CI slower than an hour",
    ),
    StopKind.AGENT_ERROR: Gap(
        "A claude -p run failed (a crash, the network, an API error, an answer it forced)",
        "Find the run's `failed` line in night.log and its run file under runs/: a failure twice "
        "in a row stopped its ticket.",
        "night-flow: claude -p runs that fail",
    ),
    StopKind.BUDGET: Gap(
        "An agent run hit maxBudgetUsd",
        "Read the run file: `num_turns` and `result` say whether it looped or the ticket was too "
        "big for one run.",
        "night-flow: tickets that need more than one run's budget",
    ),
    StopKind.REVIEW: Gap(
        "The ticket review's findings stopped a ticket",
        "Read the findings against the ticket's diff: right ones mean the implementer misses "
        "them; wrong ones mean the review needs tuning.",
        "night-flow: ticket review findings the fix doesn't clear",
    ),
    StopKind.CLAIM: Gap(
        "The script found an agent's claim untrue",
        "Read the claim in the agent's run file against the worktree: a review finding whose "
        "`file:line` is no line there, or a partial build the review found whole. A wrong "
        "pointer means the review needs tuning; a wrong check means the script does.",
        "night-flow: agent claims the script has to correct",
    ),
    StopKind.TESTS_CHANGED: Gap(
        "An agent changed the acceptance tests",
        "Compare the test file on the branch with the test writer's commit. Either the guard was "
        "wrong (the change kept what the test checks) or a test was weakened: decide which "
        "before blaming the guard or the agent. A fix step's stop names an existing test or "
        "workflow it changed; a test writer's, a file that isn't a test, a no-tests commit or a "
        "commit with its test-right answer.",
        "night-flow: agents change the acceptance tests",
    ),
    StopKind.TEST_WRONG: Gap(
        "An agent said a test is wrong",
        "Read the test it names against the ticket criterion it says the test contradicts, or "
        "the time or level it says is wrong: a wrong test points at the test writer, a right "
        "one at the agent (the implementer, the ticket review, or the CI fix when the test went "
        "red in CI). A stop that names the test writer's answer came after it already fixed or "
        "defended the test once.",
        "night-flow: acceptance tests that contradict their ticket",
    ),
    StopKind.TEST_GUARD: Gap(
        "night-flow couldn't read a ticket's protected lines",
        "Read git's error in the stop: run the same `git diff` in the ticket's worktree. Without "
        "it the script can't tell which test lines to protect, so it stops the ticket.",
        "night-flow: git diffs that hide a ticket's protected lines",
    ),
    StopKind.NO_CHANGE: Gap(
        "An agent said done but committed nothing",
        "Read the agent's message in its run file: did it find the work already done, or skip it?",
        "night-flow: agents that say done with nothing committed",
    ),
    StopKind.CLOSED: Gap(
        "PR closed by a person",
        "Open the PR: who closed it, and why? Nothing in night-flow failed if a person meant it.",
        "night-flow: say why a ticket's PR was closed",
    ),
    StopKind.CHANGED_BY_PERSON: Gap(
        "A ticket was changed by a person during the night",
        "Read the commit or edit the stop names: an owner's own step in, or something to keep "
        "out of the night?",
        "night-flow: changes a person makes during the night",
    ),
    StopKind.EDITED: Gap(
        "A ticket's text changed after the night started",
        "Open the issue's edit history: a typo fix or a bot's edit need not stop the ticket.",
        "night-flow: which edits to a ticket stop it",
    ),
    StopKind.DENIED: Gap(
        "An agent was refused a tool",
        "Read `permission_denials` in the run file: the skill needs a tool its agent isn't "
        "allowed.",
        "night-flow: allow the tools the agents need",
    ),
    StopKind.REVIEW_RUN: Gap(
        "The night's review or its fix didn't finish",
        "Run `night-flow review --v1 <date>` again and read why it stops.",
        "night-flow: the night's review stops before it ends",
    ),
    StopKind.CONFIG: Gap(
        "A config or label problem",
        "Check `night-flow config --v1` and the tickets' labels against the README's config keys "
        "and label table.",
        "night-flow: check config and labels before the night",
    ),
    StopKind.NOT_STARTED: Gap(
        "Tickets in tonight's queue never started",
        "Open each ticket: prep should have caught why it couldn't start, or left it out.",
        "night-flow prep: leave out tickets the night can't start",
    ),
    StopKind.OUTLIER: Gap(
        "A ticket cost or took far more than the others",
        "Read its run files' `num_turns` and night.log between its start and its end: a loop, a "
        "long CI wait, or a big ticket?",
        "night-flow: flag tickets that cost far more than the rest",
    ),
    StopKind.STOP: Gap(
        "A ticket stopped for another reason",
        "Read the ticket's comment and its last run file.",
        "night-flow: a ticket stop the report can't sort",
    ),
}
