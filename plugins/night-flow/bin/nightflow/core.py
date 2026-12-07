"""Settings defaults, limits, schemas, the handoff files, and the low-level helpers every module uses: running commands, the clock, stop reasons."""

import collections
import contextlib
import datetime
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]  # bin/nightflow/core.py


DEFAULTS = {
    "model": "claude-opus-5-5",  # every agent's; the model-sonnet label: a ticket's on SONNET
    "maxBudgetUsd": 5,
    "maxFixTries": 2,  # agent runs per problem on one ticket: a rebase conflict, red CI
    # None: every GitHub Actions check on the PR, and any a ruleset or branch protection requires
    "requiredChecks": None,
    "setup": "",
}


TONIGHT = "night-flow:tonight"  # the night's label: prep adds it to the tickets it checked


CAP = 3  # tickets at once on the machine; `start --cap N` changes it for one night


DROPPED = {  # settings no longer read (#197, #263), and what to do instead
    "testWriter": 'the test writer always runs; the "night-flow:tests-off" label skips it '
    "for one ticket",
    "maxTicketFixes": "a ticket's fix runs in all are twice maxFixTries",
    "models": 'every agent runs on "model"; the "night-flow:model-sonnet" label runs a '
    "ticket's test writer and implementer on Sonnet",
    "assetsBranch": "a ticket's images stay in the night folder, linked from its report page",
    "calmCheck": "a solo ticket starts as soon as no other ticket is in flight",
    "calmWaitMinutes": "a solo ticket starts as soon as no other ticket is in flight",
    "gates": "put the check in CI: a night merges only what CI checked (#262)",
    "attribution": "what night-flow posts ends with night-flow's own line",
    "label": f'the night\'s label is always "{TONIGHT}"',
    "portEnv": "agents start no servers, so no ticket gets its own port; e2e runs in CI",
    "ticketReview": "every ticket is reviewed before its push",
    "copyFiles": "git-ignored .env* files are copied into each ticket's worktree by themselves",
    "deadline": "tickets start until the queue is empty; Ctrl+C stops a night, and running "
    "ones finish",
    "cap": f"a night runs {CAP} tickets at once; `night-flow start --cap N` changes it for "
    "one night",
}


IGNORED_CONFIG = ".night-flow.json"  # a committed file at the repo's root: no longer read (#203)


HOME_DIR = ".night-flow"  # in the home folder: each repo's settings and nights


LAPTOP_CONFIG = Path(HOME_DIR) / "config.json"  # the laptop-wide file: no longer read (#203)


REPO_SETTINGS = "config.json"  # in ~/.night-flow/<owner>-<repo>/: one repo's settings, any key


# `setup` when no file sets it: the first lockfile at the repo's root decides
ATTRIBUTION = "🤖 Written by night-flow, an AI agent workflow"  # the last line of what it posts


VENV = ".venv"  # a Python worktree's own environment, which its setup makes


LOCKFILES = (  # the first one at the repo's root gives `setup`; Python's go into the worktree's VENV
    ("pnpm-lock.yaml", "pnpm install"),
    ("package-lock.json", "npm ci"),
    ("yarn.lock", "yarn install --frozen-lockfile"),
    ("uv.lock", "uv sync"),
    ("poetry.lock", "poetry install"),
    ("requirements*.txt", f"python3 -m venv {VENV} && {VENV}/bin/pip install {{requirements}}"),
    ("pyproject.toml", f"python3 -m venv {VENV} && {VENV}/bin/pip install -e ."),
)


MERGE_METHODS = ("rebase", "squash", "merge")  # the first one the repo allows merges night PRs


# an agent's answer when a test contradicts the ticket: it names both and changes nothing (#144)
TEST_WRONG = "test-wrong"


STATUS_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question", "blocked", TEST_WRONG]},
        "message": {"type": "string"},
        # optional: what the agent found outside its ticket, worth a ticket of its own (#118)
        "followUps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "why": {"type": "string"}},
                "required": ["title", "why"],
            },
        },
        # optional: titles of earlier follow-ups (handoff "follow-ups") its change addressed
        "resolved": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "message"],
}


def with_fields(**fields):
    """STATUS_SCHEMA plus required fields."""
    return {
        **STATUS_SCHEMA,
        "properties": {**STATUS_SCHEMA["properties"], **fields},
        "required": [*STATUS_SCHEMA["required"], *fields],
    }


# the build agent may also say its ticket is only partly done, and why: its PR then closes
# nothing and the issue stays open after the merge (#251)
BUILD_SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {**STATUS_SCHEMA["properties"], "partial": {"type": "string"}},
}


NO_TESTS = "no-tests"  # the test writer found no criterion a test can check


# the test writer may also answer NO_TESTS; the script accepts it only for an all-by-hand ticket
TESTS_SCHEMA = {
    **STATUS_SCHEMA,
    "properties": {
        **STATUS_SCHEMA["properties"],
        "status": {"type": "string", "enum": ["done", "question", "blocked", TEST_WRONG, NO_TESTS]},
    },
}


# the review's findings, one self-contained string each; the script numbers them for the fix agent
REVIEW_SCHEMA = with_fields(findings={"type": "array", "items": {"type": "string"}})


def objects(**fields):
    """A JSON schema array of objects with these string or integer fields, all required."""
    return {
        "type": "array",
        "items": {
            "type": "object",
            "properties": fields,
            "required": list(fields),
        },
    }


STR, INT = {"type": "string"}, {"type": "integer"}


# the fix agent's answer: the findings it fixed (with the file and the test that shows it), the
# ones it left and why, the checks it ran, and what could go wrong; the script renders the PR
# body from it (#108)
# the night review also names each item it marks covered or fixed and the `file:line` that shows
# it; an item without one is an open finding (#260)
NIGHT_REVIEW_SCHEMA = with_fields(
    findings=REVIEW_SCHEMA["properties"]["findings"], covered=objects(what=STR, proof=STR)
)


FIX_SCHEMA = with_fields(
    left=objects(finding=INT, why=STR),
    fixed=objects(finding=INT, file=STR, test=STR),
    checks=objects(command=STR, result=STR),
    danger=STR,
)


POLL = int(os.environ.get("NIGHT_FLOW_POLL", "10"))


STOP_LABEL = "night-flow:stopped"  # own label, so it never mixes with a repo's needs-human
OLD_STOP_LABEL = "night-flow-stopped"  # its old name: a night moves issues off it (#228)


SOLO = "night-flow:solo"  # set by prep: the ticket runs with no other ticket beside it


MODEL_SONNET = "night-flow:model-sonnet"  # set by prep: SONNET for the ticket's tests and build


TESTS_OFF = "night-flow:tests-off"  # set by prep: no separate test writer for the ticket


SONNET = "claude-sonnet-5-5"  # the README's label table names it too


CI_TIMEOUT = 3600  # seconds a PR may wait for checks before its ticket stops


GREEN_POLLS = 2  # polls in a row a head commit's checks must be green before the script merges it


MERGE_TRIES = 3  # merge calls per head commit GitHub may refuse before the script stops trying


SLOW_CALL = 60  # seconds: a gh call that took longer waited out a rate limit, unwatched


NO_CI_WAIT = 5 * 60  # seconds a PR may show no check at all before its ticket stops


STALL_LIMIT = 12 * 60  # seconds a PR may sit with its checks done and nothing changing


TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}  # comment authors with write access


# The files the script and the agents hand each other, in each worktree's .night-flow/ (kept
# out of git via info/exclude). Every prompt the script builds names them from here, and a test
# checks that each one a skill names is here.
HANDOFF = {
    "ticket": "ticket.md",  # the ticket, for every agent on it
    "spec": "spec.md",  # the spec the ticket belongs to
    "notes": "notes.md",  # prep's shared decisions for tonight
    "tonight": "tonight.md",  # the other tickets tonight
    "tickets": "tickets.md",  # the night review: tonight's merged tickets
    "findings": "findings.md",  # the night review's findings, for its fix agent
    "already-failing": "already-failing.md",  # failures on the default branch before tonight
    "no-test-writer": "no-test-writer.md",  # tells /night-flow:ticket to write the tests
    "pr": "pr.md",  # the ticket agent's PR body, if it wrote one
    "evidence": "evidence",  # the ticket agent's images, copied to the night folder's IMAGES
    "setup-failed": "setup-failed.md",  # tells /night-flow:review to review by reading
    "diff": "diff.patch",  # the ticket's own change, for /night-flow:ticket-review
    "stale-docs": "stale-docs.md",  # doc lines naming what the diff removed, for the review
    "review-findings": "review-findings.md",  # the ticket review's findings, for the fix
    "protected-tests": "protected-tests.md",  # the test writer's lines, for the later agents
    "changed-tests": "changed-tests.md",  # existing tests the builder changed, for the review
    "ci-log": "ci.log",  # failed CI logs, for the fix agent
    "follow-ups": "follow-ups.md",  # tonight's open follow-ups, for the agent to resolve
}


def handoff(name):
    """A handoff file's path in a worktree, e.g. ".night-flow/ticket.md"."""
    return f".night-flow/{HANDOFF[name]}"


IMAGES = "images"  # in the night folder: a ticket's evidence files, images/<n>/<file>


# characters of pr.md in a PR body: GitHub takes 65,536, and Linux one argument (gh's --body)
# of 128 KiB, which 30,000 characters of up to 4 bytes each stay under
MAX_BODY = 30000


NOTES_MARKER = "## night-flow notes"  # first line of prep's notes comment on the spec issue


GIT_LOCK = threading.Lock()  # one git command at a time: worktrees share refs


HEARTBEAT = 240  # seconds between plain "what each ticket is doing" lines


VIEW_EVERY = 0.25  # seconds between redraws of the live view on a terminal (its spinner)


QUEUE_LIMIT = 500  # the most tickets the night's snapshot reads


# the issue fields each read takes, defined once
QUEUE_FIELDS = "number,title,body,labels,assignees"  # the night's snapshot of its queue


READY_FIELDS = "number,title,state,labels,assignees,blockedBy,subIssuesSummary"  # can it start?


TICKET_FIELDS = "number,title,body,comments,parent"  # a ticket, as the agents read it


SPEC_FIELDS = "number,title,body,comments"  # its spec


ISSUE_POLL = 300  # seconds between new-issue checks, and between queue re-reads when no slot freed


GH_TRIES = 3  # tries of a gh command that fails on a network error or a GitHub 5xx


GH_BACKOFF = 5  # seconds before the 2nd try, doubled before each later one


LIMIT_WAITS = 5  # rate-limit waits for one gh command before the night stops


USAGE_WAITS = 3  # usage-limit waits for one agent run before the night stops


SECONDARY_WAIT = 60  # seconds to wait out a secondary rate limit, which has no reset time


MAX_WAIT = datetime.timedelta(hours=5)  # the longest wait for a limit to reset


USAGE_MARGIN = datetime.timedelta(minutes=1)  # after a usage limit's reset, before the run again


# a claude -p run refused by the subscription's usage limit, in the words Claude Code has used
USAGE_LIMIT = re.compile(
    r"usage limit|hit your (?:[\w-]+ )*limit|(?:5-hour|session|weekly|opus|sonnet) limit reached",
    re.I,
)

# a claude -p run refused because the API key's organization has no credit left (#241)
NO_CREDIT = re.compile(r"credit balance is too low", re.I)


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


RATE_LIMITED = re.compile(r"rate limit|HTTP 429", re.I)


# GitHub refusing a merge method: the repo's settings or a ruleset allow another one
METHOD_REFUSED = re.compile(
    r"merge method|merges? (are|is) not allowed|not allowed on this repo", re.I
)


# GitHub refusing a merge because a branch moved since the poll: the next poll sees the new state
MOVED = re.compile(r"(head|base) branch was modified", re.I)


# GitHub refusing a merge because the PR conflicts, before it says so on the PR (#196): a
# conflict, so the ticket rebases
UNMERGEABLE = re.compile(r"is not mergeable|merge commit cannot be cleanly created", re.I)


def clip(text, limit=300):
    """The end of `text` in at most `limit` characters, cut at a word or line boundary and
    marked with "…" (#196); one word longer than that is cut where it must be."""
    if len(text) <= limit:
        return text
    cut = text[len(text) - limit + 1 :]
    if not text[-len(cut) - 1].isspace():
        space = re.search(r"\s", cut)
        if space:
            cut = cut[space.end() :]
    return "…" + cut.lstrip()


# a network-class error of gh or git: DNS, a refused or reset connection, a timeout, a GitHub 5xx
TRANSIENT = re.compile(
    r"HTTP 5\d\d|returned error: 5\d\d|timeout|timed out|connection (reset|refused)"
    r"|could not resolve|no such host|failed to connect|unexpected EOF|early EOF"
    r"|remote end hung up|TLS handshake|network is unreachable|broken pipe",
    re.I,
)

# the git commands that talk to GitHub: a network error gets GH_TRIES tries (#237)
NETWORK_GIT = ("fetch", "push", "ls-remote")


class Stopped(BaseException):
    """The owner pressed Ctrl+C: a ticket's thread ends quietly. Not an Exception, so the
    handlers that stop a ticket or the night on any error don't catch it."""


class NightStop(RuntimeError):
    """Stop the night with this plain reason, e.g. a limit that resets too late."""


class NetworkError(RuntimeError):
    """A gh or git command still failed on the network after its tries (#237): it stops the
    ticket it belongs to, never the night."""


class TicketStop(RuntimeError):
    """Stop only this ticket (or the review, or its fix) with this reason, e.g. an agent run
    that hit maxBudgetUsd: one expensive ticket is not a problem with the night."""


# what a ticket is doing, or waits for, and since when (a clock() time)
Step = collections.namedtuple("Step", "text since")


# one running claude -p: `ticket` is its number, or "night" for the review and its fix;
# `kind` its role (tests, build, review, fix, rebase); `start` a clock() time
Agent = collections.namedtuple("Agent", "ticket kind start process")


def _exec(cmd, cwd, shell, env=None):
    # `env` adds to the environment; a None value takes that variable out
    env = {k: v for k, v in {**os.environ, **env}.items() if v is not None} if env else None
    if not shell and cmd[0] == "git":
        with GIT_LOCK:
            r = subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, text=True, env=env)  # noqa: S603
    else:
        # a setup string from the owner's config runs through the shell on purpose
        r = subprocess.run(  # noqa: S603
            cmd, check=False, cwd=cwd, capture_output=True, text=True, shell=shell, env=env
        )
    if r.returncode in (-signal.SIGINT, 128 + signal.SIGINT):
        raise Stopped  # Ctrl+C reached this command too: not a failure of the ticket
    return r


COMMAND_LIMIT = 30 * 60  # a setup command is stopped after this (#223)
KILLED_OUTPUT_WAIT = 5  # seconds to read what a stopped command wrote, then give up on the rest


def run_command(cmd, cwd, env=None, limit=None, stopping=lambda: False):
    """Run the shell command `cmd` (the setup command from the config) in `cwd`
    with no stdin, so a test runner's watch mode can't wait for input (#223), `env` added to
    its environment (a None value takes a variable out), for at most `limit` seconds
    (COMMAND_LIMIT). Return (returncode, output); returncode None when it ran over. It runs
    in a process group of its own: when it runs over, or `stopping()` turns true (Ctrl+C),
    it and everything it started are stopped."""
    env = {k: v for k, v in {**os.environ, **(env or {})}.items() if v is not None}
    p = subprocess.Popen(  # noqa: S602  a command from the config runs through the shell
        cmd,
        shell=True,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    end = time.monotonic() + (COMMAND_LIMIT if limit is None else limit)
    try:
        while True:
            try:
                out, _ = p.communicate(timeout=max(0, min(1, end - time.monotonic())))
                return p.returncode, out
            except subprocess.TimeoutExpired:
                if stopping():
                    raise Stopped from None
                if time.monotonic() >= end:
                    break
    except BaseException:  # Ctrl+C on this thread, or the night stopping
        _kill_group(p)
        raise
    _kill_group(p)
    try:
        return None, p.communicate(timeout=KILLED_OUTPUT_WAIT)[0]
    except subprocess.TimeoutExpired as e:  # a server that left the group holds the pipe open
        p.stdout.close()
        p.wait()
        out = e.stdout or ""
        return None, out.decode(errors="replace") if isinstance(out, bytes) else out


def ran_over():
    """The end of a stop reason for a command that ran over COMMAND_LIMIT."""
    return f"ran over {COMMAND_LIMIT // 60} minutes and was stopped"


def _kill_group(p):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGKILL)


def write_json(path, data):
    """Write `data` as JSON all at once: to a temporary file beside `path`, then renamed over it,
    so a write cut off half-way leaves the previous file whole."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def retrying(attempt, what, log=None):
    """Call `attempt` (it returns a CompletedProcess) again while it fails on the network
    (TRANSIENT), at most GH_TRIES times in all, waiting GH_BACKOFF seconds, doubled each time,
    before each new try, with one line to `log` naming `what`. Return the last result."""
    tries = 0
    while True:
        r = attempt()
        tries += 1
        err = (r.stderr or r.stdout or "").strip()
        if not r.returncode or not TRANSIENT.search(err) or tries >= GH_TRIES:
            return r
        seconds = GH_BACKOFF * 2 ** (tries - 1)
        if log:
            log(f"{what} failed ({err[-120:]}), trying again in {seconds} s")
        pause(seconds)


def online(cmd):
    """True for a command that talks to GitHub: gh, or a NETWORK_GIT command."""
    return cmd[0] == "gh" or (cmd[0] == "git" and len(cmd) > 1 and cmd[1] in NETWORK_GIT)


def failed(cmd, err):
    """The error for a command that failed: a NetworkError when it talks to GitHub and the
    network is why."""
    kind = NetworkError if online(cmd) and TRANSIENT.search(err) else RuntimeError
    return kind(f"{' '.join(map(str, cmd))} failed: {err[-500:]}")


def run(*cmd, cwd=None, env=None):
    """Run a command; return its output text. Throw if it fails. `env` adds to its environment."""
    r = _tried(cmd, cwd, env)
    if r.returncode:
        raise failed(cmd, (r.stderr or r.stdout).strip())
    return r.stdout.strip()


def try_run(*cmd, cwd=None, env=None):
    """Run a command; never throw. Return the result (.returncode, .stdout, .stderr).
    One string argument (e.g. `setup` from the config) runs through the shell. A git command
    that talks to GitHub (NETWORK_GIT) is tried again on a network error."""
    return _tried(cmd[0] if len(cmd) == 1 else cmd, cwd, env)


def _tried(cmd, cwd, env):
    """One run of `cmd` (a string runs through the shell); a git command that talks to
    GitHub gets GH_TRIES tries on a network error."""
    shell = isinstance(cmd, str)
    if shell or cmd[0] != "git" or not online(cmd):
        return _exec(cmd, cwd, shell, env)
    return retrying(lambda: _exec(cmd, cwd, False, env), " ".join(cmd[:2]))


def now():
    """The local time; tests replace it with a fake clock."""
    return datetime.datetime.now()


def clock():
    """Seconds for measuring waits; tests replace it with a fake clock."""
    return time.monotonic()


def pause(seconds):
    """Sleep; tests replace it so a wait takes no time."""
    time.sleep(seconds)


def names(checks):
    return ", ".join(c["name"] for c in checks)


def run_ids(checks):
    return sorted({m for c in checks for m in re.findall(r"/runs/(\d+)", c["link"])})


def elapsed(seconds):
    """How long, for the terminal: "40 s", "9 min", "1 h 5 min"."""
    s = int(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min"


def who(key):
    """A view key or agent's ticket as the terminal names it: "#3", "night", "queue"."""
    return f"#{key}" if isinstance(key, int) else key


def role(ticket, kind):
    """An agent's role for the terminal: "ticket review" and "night review" by their own names
    (a run from an older version says just "review")."""
    if kind == "review":
        return "ticket review" if isinstance(ticket, int) else kind
    return kind.replace("-", " ")


def on_tty(out):
    """A terminal that can redraw lines in place, not a pipe or a file."""
    return out.isatty() and os.environ.get("TERM", "dumb") != "dumb"


def usd(x):
    """A run's cost in dollars; anything that isn't a number counts as 0."""
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def pr_number(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


NIGHT = "_night"  # results.json's entry for the night itself, not a ticket


def cut(text, n=160):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"
