"""The kinds of stops and gaps, and a stop's reason: its text and its kind."""

import collections
import re

from .core import RATE_LIMITED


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
    """The Reason a TicketStop or NightStop carries; an older plain text gets its kind from
    its words."""
    arg = e.args[0] if e.args else ""
    return arg if isinstance(arg, Reason) else Reason(stop_kind(str(arg)), str(arg))


def crash(text):
    """An unexpected error's reason: "github" when GitHub's rate limit is in its words."""
    return Reason("github" if RATE_LIMITED.search(text) else "crash", text)


# -- gaps: what the night shows about night-flow itself ------------------------
# Found by the script from the night's own files, never by an agent: each kind has one way
# to check it and a ticket title to propose. The owner files the ones they want.
Gap = collections.namedtuple("Gap", "what check title")  # what happened, a check, a ticket


GAPS = {  # kind -> Gap, in the order the report lists them
    "unfinished": Gap(
        "The night ended with a ticket still running",
        "Read the last lines of night.log: a night killed by sleep, a closed terminal or a crash "
        "outside the queue loop leaves no NIGHT STOPPED line.",
        "night-flow: a night that dies mid-way says why in the report",
    ),
    "crash": Gap(
        "An unexpected error stopped the night",
        "Find the traceback in night.log and write a test that raises the same error from fake "
        "state.",
        "night-flow: handle the error that stopped the night",
    ),
    "github": Gap(
        "GitHub's rate limit or errors stopped or slowed the night",
        "Run `gh api rate_limit` at the start and the end of the next night of the same size: "
        "the drop is the night's GitHub calls.",
        "night-flow: fewer GitHub calls per night",
    ),
    "usage": Gap(
        "A usage limit stopped or paused the night",
        "Add up the agent runs and their cost before the first limit line in night.log and "
        "compare with what the subscription allows in five hours.",
        "night-flow: fit a night into the subscription's usage limit",
    ),
    "new-issues": Gap(
        "New issues stopped the night",
        "Open each new issue: if a bot or a template made it, it need not stop the night.",
        "night-flow: decide which new issues stop a night",
    ),
    "setup": Gap(
        "The repo's setup failed",
        "Run the config's `setup` in a fresh worktree of the night branch.",
        "night-flow: check `setup` before the first ticket starts",
    ),
    "question": Gap(
        "Prep let through a ticket that stopped on a question or a blocker",
        "Run /night-flow:prep on this ticket alone: if it doesn't ask what the agent asked, "
        "prep's checks miss it.",
        "night-flow prep: ask the questions that stop tickets at night",
    ),
    "ci": Gap(
        "CI went red on a PR",
        "Run the failed check's command on the branch (`gh run view <id> --log-failed` shows it): "
        "if the agent's own checks pass there, they don't run what CI runs.",
        "night-flow: the agent's checks miss what CI catches",
    ),
    "gate": Gap(
        "A gate failed after the agent said done",
        "Run the gate on the agent's commit before the fix: if it fails, the agent didn't run "
        "the gates before it answered.",
        "night-flow: the agents run the gates before they say done",
    ),
    "rebase": Gap(
        "Tickets conflicted on the night branch",
        "`gh pr diff <pr> --name-only` for the tickets that ran side by side: shared files mean "
        "prep's lanes should have kept them apart.",
        "night-flow prep: put tickets that change the same files in one lane",
    ),
    "unmerged": Gap(
        "GitHub refused to merge a green PR",
        "Read GitHub's answer in the night.log line, then `gh pr view <pr> --json "
        "mergeStateStatus` and the repo's rules for night/**: a review or an up-to-date branch?",
        "night-flow: green PRs GitHub won't merge",
    ),
    "no-ci": Gap(
        "A PR got no CI checks",
        "Read the triggers in .github/workflows: does `pull_request` run for PRs into night/**? "
        "Without it the night merges on the gates alone.",
        "night-flow: PRs into night branches get no CI",
    ),
    "slow-ci": Gap(
        "CI took longer than the night waits",
        "Compare the PR's check run times on GitHub with the 60 minutes the script waits.",
        "night-flow: what to do with CI slower than an hour",
    ),
    "agent-error": Gap(
        "A claude -p run failed (a crash, the network, an API error)",
        "Find the run's `failed` line in night.log and its run file under runs/: a failure twice "
        "in a row stopped its ticket.",
        "night-flow: claude -p runs that fail",
    ),
    "budget": Gap(
        "An agent run hit maxBudgetUsd",
        "Read the run file: `num_turns` and `result` say whether it looped or the ticket was too "
        "big for one run.",
        "night-flow: tickets that need more than one run's budget",
    ),
    "review": Gap(
        "The ticket review's findings stopped a ticket",
        "Read the findings against the ticket's diff: right ones mean the implementer misses "
        "them; wrong ones mean the review needs tuning.",
        "night-flow: ticket review findings the fix doesn't clear",
    ),
    "tests-changed": Gap(
        "An agent changed the acceptance tests",
        "Compare the test file on the branch with the test writer's commit. Either the guard was "
        "wrong (the change kept what the test checks) or a test was weakened: decide which "
        "before blaming the guard or the agent.",
        "night-flow: agents change the acceptance tests",
    ),
    "test-wrong": Gap(
        "An agent said a test is wrong",
        "Read the test it names against the ticket criterion it says the test contradicts: a "
        "wrong test points at the test writer, a right one at the agent.",
        "night-flow: acceptance tests that contradict their ticket",
    ),
    "no-change": Gap(
        "An agent said done but committed nothing",
        "Read the agent's message in its run file: did it find the work already done, or skip it?",
        "night-flow: agents that say done with nothing committed",
    ),
    "closed": Gap(
        "PR closed by a person",
        "Open the PR: who closed it, and why? Nothing in night-flow failed if a person meant it.",
        "night-flow: say why a ticket's PR was closed",
    ),
    "changed-by-person": Gap(
        "A ticket was changed by a person during the night",
        "Read the commit or edit the stop names: an owner's own step in, or something to keep "
        "out of the night?",
        "night-flow: changes a person makes during the night",
    ),
    "edited": Gap(
        "A ticket's text changed after the night started",
        "Open the issue's edit history: a typo fix or a bot's edit need not stop the ticket.",
        "night-flow: which edits to a ticket stop it",
    ),
    "denied": Gap(
        "An agent was refused a tool",
        "Read `permission_denials` in the run file: the skill needs a tool its agent isn't "
        "allowed.",
        "night-flow: allow the tools the agents need",
    ),
    "review-run": Gap(
        "The night's review or its fix didn't finish",
        "Run `night-flow review <date>` again and read why it stops.",
        "night-flow: the night's review stops before it ends",
    ),
    "config": Gap(
        "A config or label problem",
        "Check `night-flow config` and the tickets' labels against the README's config keys and "
        "label table.",
        "night-flow: check config and labels before the night",
    ),
    "images": Gap(
        "A ticket's images were not published",
        "Push one image to the assets branch by hand and read git's error.",
        "night-flow: PR images that don't reach the assets branch",
    ),
    "not-started": Gap(
        "Tickets in tonight's queue never started",
        "Open each ticket: prep should have caught why it couldn't start, or left it out.",
        "night-flow prep: leave out tickets the night can't start",
    ),
    "outlier": Gap(
        "A ticket cost or took far more than the others",
        "Read its run files' `num_turns` and night.log between its start and its end: a loop, a "
        "long CI wait, or a big ticket?",
        "night-flow: flag tickets that cost far more than the rest",
    ),
    "stop": Gap(
        "A ticket stopped for another reason",
        "Read the ticket's comment and its last run file.",
        "night-flow: a ticket stop the report can't sort",
    ),
}


# Frozen: STOP_KINDS and LOG_KINDS only sort what nights from before kinds (0.4.18) wrote. A
# newer night gives each stop its kind in results.json and each event a "[kind]" tag in
# night.log, decided per reason and per line, so a night with mixed versions renders right.
STOP_KINDS = (  # a stop reason's kind: the first pattern its start matches (the script's
    # own words; an agent's message after them could match anything)
    (r"unexpected error|error:", "crash"),
    (r"GitHub rate limit", "github"),
    (r"usage limit", "usage"),
    (r"new issue", "new-issues"),
    (r"setup failed", "setup"),
    (r"\w+ agent run hit maxBudgetUsd", "budget"),
    (r"the implementer changed the acceptance tests", "tests-changed"),
    (r"rebase conflict|could not rebase|the rebase agent", "rebase"),
    (r"CI (still )?red", "ci"),
    (r"gate `", "gate"),
    (r"\S+ not merged: ", "unmerged"),
    (r"no CI and no test command", "no-ci"),
    (r"timed out after", "slow-ci"),
    (r"(the )?ticket review", "review"),
    (r"the issue text changed", "edited"),
    (r"(agent|test writer) reported done", "no-change"),
    (r"(agent|test writer) says", "question"),
)


LOG_KINDS = (  # night.log lines that show a gap even when the ticket went on
    (r"^#\S+ CI red .*, fix try|CI red .*, re-running once", "ci"),
    (r"^#\S+ gate `.*` failed, fix try", "gate"),
    (r"^#\S+ (PR conflicts with|rebase conflict)", "rebase"),
    (r"^\S+ merge refused: ", "unmerged"),
    (r"^\S+ no CI checks ran on ", "no-ci"),
    (r"^GitHub rate limit, retrying|^gh \S+ \S+ .*failed", "github"),  # a retry, or given up
    (r"^\S+ \w+: usage limit, retrying", "usage"),  # "#3 build: …", "night review: …"
    (r"^WARNING: ANTHROPIC_API_KEY|^#\d+ ignoring unknown label", "config"),
    (r"^#\S+ images not published", "images"),
    (r"^review: .*reading only|^review (failed|stopped): ", "review-run"),
)


def stop_kind(reason):
    """A stop reason's gap kind. A night stop on a ticket starts with its number: skipped."""
    reason = re.sub(r"^#\d+ ", "", reason)
    kind = next((k for pattern, k in STOP_KINDS if re.match(pattern, reason)), "stop")
    return "github" if kind == "crash" and RATE_LIMITED.search(reason) else kind
