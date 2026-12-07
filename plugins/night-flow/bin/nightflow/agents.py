"""One agent run per role, with that role's checks inside, and the `claude -p` runner."""

import collections
import datetime
import json
import re

from .core import (
    MONTHS,
    NO_CREDIT,
    NO_TESTS,
    PLUGIN,
    STATUS_SCHEMA,
    TEST_WRONG,
    USAGE_LIMIT,
    USAGE_WAITS,
)
from .errors import NightStop, TicketStop
from .kinds import Reason
from .process import now, pause, run, try_run
from .protected_lines import broken
from .text import cut, who
from .worktrees import head

# what every night agent shares, added once to each prompt (#208): its skill says the rest
NIGHT_RULES = """Rules for every night-flow agent:
- Read the ticket and its context from the files night-flow wrote in `.night-flow/` \
(`.night-flow/ticket.md`, `.night-flow/spec.md`, `.night-flow/tonight.md`, \
`.night-flow/notes.md`, `.night-flow/tickets.md`, each if it exists). Don't fetch issues from \
GitHub.
- Follow the repo's checks and coding rules (its AGENTS.md, CLAUDE.md, linters, tests). \
night-flow claims issues, writes `Closes` and its own attribution line, and publishes, so \
skip the repo's PR procedure (assets branches, PR monitors, claiming, attribution lines): \
your PR text ends with your own last line of content.
- Run fast checks only (lint, types, the unit tests for the files you touched). CI runs e2e and \
the full suite on the PR and is the judge: never run them yourself, and start no server for \
them (tickets run at once, and their servers would fight over ports).
- Checks listed after these rules as failing in the default branch's last CI run (also in \
`.night-flow/already-failing.md`) already failed before tonight. Those failures aren't yours: don't fix them, don't stop on them, and \
don't count them as findings; name them as already failing where you give the test results.
- Temporary files and copies (of data, of a build) go inside `$TMPDIR`: night-flow gives each \
run its own, deletes it at the end, and stops any process your run leaves running. Run each \
cleanup step (`rm`, `kill`) as a command of its own, never chained with `&&` or `;` to \
`git add` or `git commit`.
- Worth doing but outside your task (a bug in code it doesn't touch, a missing test \
elsewhere, a cleanup)? Don't do it, and don't make it a finding: put it in `followUps`, each \
with `title` (a short issue title) and `why` (one line). The morning review offers to file \
each one. If your commits addressed one listed in `.night-flow/follow-ups.md`, put its title \
in `resolved`."""


def agent_cmd(cfg, prompt, kind, wt, schema=STATUS_SCHEMA):
    """The `claude -p` command line for one agent run in worktree `wt`."""
    # --strict-mcp-config drops the repo's own .mcp.json too, unless it is named here
    mcp = wt / ".mcp.json"
    return [
        "claude",
        "-p",
        prompt,
        *(["--mcp-config", str(mcp)] if mcp.exists() else []),
        # the agent reads the ticket from handoff("ticket"), never straight from GitHub
        "--disallowedTools",
        "Bash(git push:*)",
        "Bash(gh pr merge:*)",
        "Bash(gh issue:*)",
        "Bash(gh api:*)",
        # repo settings only, not the runner's own skills, hooks and MCP servers. Not --bare: it would
        # also skip night-flow's guard hook, which --plugin-dir loads.
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--plugin-dir",
        str(PLUGIN),
        "--model",
        cfg["model"],
        "--permission-mode",
        "auto",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(cfg["maxBudgetUsd"]),
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema),
    ]


def hit_budget(data):
    """A claude -p result that ended on --max-budget-usd."""
    return (
        data.get("subtype") == "error_max_budget_usd"
        or data.get("terminal_reason") == "budget_exhausted"
    )


def run_text(data):
    """A claude -p result's message and errors, as one string."""
    return f"{data.get('result') or ''} {' '.join(map(str, data.get('errors') or []))}"


def hit_usage_limit(data):
    """A claude -p result refused by the subscription's usage limit (not by maxBudgetUsd)."""
    return data.get("api_error") == "usage_limit_reached" or bool(
        USAGE_LIMIT.search(run_text(data))
    )


def usage_reset(data, at):
    """When the usage limit that refused this run resets, as a local time after `at`, or None.
    From rate_limit_info.resetsAt where claude -p gives it, else from the message text:
    "Claude AI usage limit reached|<epoch>" (older) or "... resets 3pm" / "resets Aug 8, 3:30pm"."""
    info = (data.get("api_error_params") or {}).get("rate_limit_info") or {}
    epoch = info.get("resetsAt")
    text = run_text(data)
    m = re.search(r"limit reached\|(\d{9,})", text)
    if not epoch and m:
        epoch = int(m.group(1))
    if epoch:
        return datetime.datetime.fromtimestamp(epoch)
    m = re.search(
        r"resets (?:at )?(?:([a-z]{3})\w* (\d{1,2}),? (?:at )?)?(\d{1,2})(?::(\d\d))?\s*([ap]m)?\b",
        text,
        re.I,
    )
    if not m or (not m.group(4) and not m.group(5)):  # a bare number is not a time
        return None
    month, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0) if half else int(hour)
    if hour > 23 or (month and month.lower() not in MONTHS):
        return None
    t = at.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
    if not month:
        return t if t > at else t + datetime.timedelta(days=1)
    try:
        t = t.replace(month=MONTHS.index(month.lower()) + 1, day=int(day))
        return t if t > at else t.replace(year=t.year + 1)
    except ValueError:  # no such day
        return None


REVIEWERS = ("ticket-review", "night-review")  # roles that may only read the code


ROLE_NAMES = {
    "tests": "test writer",
    "build": "implementer",
    "fix": "fix agent",
    "rebase": "rebase agent",
    "ticket-review": "ticket review",
    "night-review": "night review",
}


Outcome = collections.namedtuple("Outcome", "answer problem")


def committed(wt, before):
    """The agent made at least one commit since `before`."""
    return run("git", "rev-list", "--count", f"{before}..HEAD", cwd=wt) != "0"


def run_role(  # noqa: PLR0913
    ask,
    role,
    n,
    wt,
    prompt,
    *,
    schema=STATUS_SCHEMA,
    cfg=None,
    tests=None,
    what="",
    kind="question",
    may_skip=False,
    guard=broken,
    known="",
):
    """Run the agent for `role` (tests, build, fix, rebase, ticket-review, night-review) in
    worktree `wt` and check its work as that role's rules say. Return Outcome(answer, problem):
    problem is a Reason to stop on, or None. `tests` are the test writer's lines the agent may
    not change; `what` leads each problem's text; `kind` is the kind of a not-done answer (and,
    for a fix, of no commit); a fix with `may_skip` may commit nothing. A budget hit, a usage
    limit, Ctrl+C or a crash still raises from `ask`. `known` lists the checks already failing
    on the default branch (#254), after the rules."""
    before = head(wt)
    prompt = f"{prompt}\n\n{NIGHT_RULES}" + (f"\n\n{known.strip()}" if known else "")
    answer = ask(n, wt, prompt, role, schema=schema, **({"cfg": cfg} if cfg else {}))
    problem = role_problem(role, wt, before, answer, tests or {}, what, kind, may_skip, guard)
    return Outcome(answer, problem)


def role_problem(role, wt, before, answer, tests, what, kind, may_skip, guard):  # noqa: C901, PLR0913
    """Why the agent's work for `role` stops its ticket (or the review), or None."""
    name = ROLE_NAMES.get(role, f"{role} agent")
    lead = f"{what}; " if what else ""
    status, message = answer.get("status"), answer.get("message", "")
    if role == "rebase":
        for d in ("rebase-merge", "rebase-apply"):
            if (wt / run("git", "rev-parse", "--git-path", d, cwd=wt)).exists():
                try_run("git", "rebase", "--abort", cwd=wt)  # unfinished: the next try starts clean
                break
    if role in REVIEWERS:
        if head(wt) != before:
            return Reason("review", f"{lead}the {name} committed; it may only read the code")
        # its test run may rewrite tracked files (a snapshot, a lockfile): undone, not a stop
        run("git", "checkout", "--", ".", cwd=wt)
    changed = guard(wt, before, tests)
    if changed:
        return Reason("tests-changed", f"{lead}the {name} changed the acceptance tests: {changed}")
    if status == TEST_WRONG:
        return Reason("test-wrong", f"{lead}the {name} says a test is wrong: {message}")
    if status != "done" and not (role == "tests" and status == NO_TESTS):
        return Reason(kind, f"{lead}the {name} says {status}: {message}")
    if status == "done" and role in ("tests", "build", "fix") and not committed(wt, before):
        if role == "fix" and may_skip:
            return None
        return Reason(
            kind if role == "fix" else "no-change",
            f"{lead}the {name} said done but made no commits",
        )
    if role == "tests":
        left = run("git", "status", "--porcelain", "--untracked-files=no", cwd=wt)
        if left:
            return Reason(
                "no-change",
                f"{lead}the test writer left changes it didn't commit: {cut(left, 200)}",
            )
    return None


def claude_signed_in(run_cmd=run):
    """Whether `claude auth status` says claude -p is signed in."""
    try:
        return bool(json.loads(run_cmd("claude", "auth", "status")).get("loggedIn"))
    except (RuntimeError, ValueError, AttributeError):
        return False


AGENT_RETRY = 60  # seconds before a failed claude -p runs once more: a network blip passes (#183)


def retry_pause(seconds):
    """The pause before that run: core's, looked up at the call, so tests can patch it."""
    pause(seconds)


class Runner:
    """Runs one `claude -p` for an agent and returns its structured answer. `launch(n, kind, wt,
    cmd)` starts the process and returns its CompletedProcess (the seam tests replace);
    `wait_for_usage(label, at)` waits out a usage limit or raises NightStop."""

    def __init__(  # noqa: PLR0913
        self,
        cfg,
        launch,
        wait_for_usage,
        log=None,
        spend=None,
        pause=None,
        signed_in=None,
    ):
        self.cfg, self.launch, self.wait_for_usage = cfg, launch, wait_for_usage
        self.log = log or (lambda *a, **k: None)
        self.spend = spend or (lambda *a: None)
        self.pause = pause or retry_pause
        self.signed_in = signed_in or claude_signed_in

    def ask(self, n, wt, prompt, kind, schema=STATUS_SCHEMA, cfg=None):
        """One agent run, on `cfg` (a ticket's own, else the night's); return its structured
        answer (status, message, ...). The agent answering blocked or question is the caller's
        to handle. claude -p itself failing:
        - maxBudgetUsd hit: TicketStop, only this ticket (or the review, or its fix) stops;
        - the usage limit: wait for its reset and run it again, or NightStop if that's too late;
        - out of credit (#241): NightStop at once;
        - anything else (a crash, the network, an API error): run once more after AGENT_RETRY;
          a second failure is a TicketStop, or a NightStop when claude is signed out (#183)."""
        cmd = agent_cmd(cfg or self.cfg, prompt, kind, wt, schema)
        label = f"{who(n)} {kind}"
        waits, failed = 0, False
        while waits < USAGE_WAITS:
            self.log(f"#{n} {kind} run started")  # the report times each run from the log (#110)
            r = self.launch(n, kind, wt, cmd)
            try:
                data = json.loads(r.stdout)
            except ValueError:
                data = None
            error = None
            if not isinstance(data, dict):
                if not USAGE_LIMIT.search(r.stderr):
                    error = f"claude -p exit {r.returncode}: {r.stderr.strip()[-500:]}"
                data = {"result": r.stderr}
            else:
                self.log(f"#{n} {kind} run: ${data.get('total_cost_usd', 0):.2f}")
                self.spend(n, data.get("total_cost_usd"))
                out = data.get("structured_output")
                if not (r.returncode or data.get("is_error")) and isinstance(out, dict):
                    return out
                if hit_budget(data):
                    raise TicketStop(
                        Reason(
                            "budget",
                            f"{kind} agent run hit maxBudgetUsd (${self.cfg['maxBudgetUsd']})",
                        )
                    )
                if not hit_usage_limit(data):
                    error = f"claude -p failed: {run_text(data).strip()[-500:]}"
            if NO_CREDIT.search(run_text(data)):  # no second try: credit won't come back
                raise NightStop(
                    Reason(
                        "agent-error",
                        "claude -p is out of credit: add credit to the API key's organization "
                        f"(Billing in the Claude Console), then start again ({cut(run_text(data).strip(), 200)})",
                    )
                )
            if error:
                self.failed(n, kind, error, failed)
                failed = True
                continue
            waits += 1
            self.wait_for_usage(label, usage_reset(data, now()))
        raise NightStop(
            Reason("usage", f"usage limit: {label} still refused after {USAGE_WAITS} waits")
        )

    def failed(self, n, kind, error, before):
        """claude -p failed with `error`: pause before the one more run, or, failed `before`
        too, stop the ticket; signed out, the night."""
        if not before:
            self.log(
                f"#{n} {kind} run failed, running it again in {AGENT_RETRY}s: {cut(error, 200)}",
                kind="agent-error",
            )
            self.pause(AGENT_RETRY)
            return
        if not self.signed_in():
            raise NightStop(
                Reason(
                    "agent-error",
                    "claude -p is not signed in. Run `claude auth login`, or for unattended "
                    f"nights `claude setup-token` and export CLAUDE_CODE_OAUTH_TOKEN ({error})",
                )
            )
        raise TicketStop(Reason("agent-error", f"{kind} agent run failed twice: {error}"))
