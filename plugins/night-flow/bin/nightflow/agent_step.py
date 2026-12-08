"""The shared runner: run one step, from its brief to the problem its work shows, if any."""

import collections
import re

from . import process
from .core import TEST_WRONG, handoff
from .protected_lines import WORKFLOWS, broken, changed_files, edited_tests, held
from .stops import Reason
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


def with_rules(prompt, known=""):
    """An agent's prompt with the rules every night agent shares, then `known`: the checks
    already failing on the default branch (#254), if any."""
    return f"{prompt}\n\n{NIGHT_RULES}" + (f"\n\n{known.strip()}" if known else "")


# what every step runs on: the ticket's `number` ("night" for the night's steps), its
# `worktree`, its `branch` (None for the night review, which reads the night branch detached),
# its `pr` once open (else None), and its `start`: the ref its own work branched from (the
# night branch for a ticket, the night start tag for the night's steps), else None
Ticket = collections.namedtuple("Ticket", "number worktree branch pr start", defaults=(None,))

# what a step's agent is given: `skill`, the night-flow skill it runs; `line`, one more line of
# instructions after it (or ""); `handoffs`, {handoff name: text} the script writes in the
# worktree first; `on`, what the skill runs on: the ticket's number when None, the night's
# date for the night's steps
Brief = collections.namedtuple("Brief", "skill line handoffs on", defaults=(None,))

# what a step's run gives back: its agent's `answer`, and the `problem` its work shows (a
# Reason), or None
Outcome = collections.namedtuple("Outcome", "answer problem")


def run_step(ask, step, ticket, *, tests=None, facts=None, known=""):
    """Run `step`'s agent on `ticket` (a Ticket) in its worktree, then check its work: first
    the checks every step shares, then the step's own verify. Return Outcome(answer, problem):
    problem is a Reason, or None. `ask` makes the one `claude -p` call (AgentRunner.ask, with
    the ticket's settings); `tests` the test writer's lines no agent may change; `facts` what
    the step's brief takes besides the ticket, as {name: value}; `known` the checks already
    failing on the default branch, for the agent's prompt. A budget hit, a usage limit, Ctrl+C
    or a crash still raises from `ask`."""
    wt = ticket.worktree
    before = start_of(wt)
    brief = step.brief(ticket, **(facts or {}))
    for name, text in brief.handoffs.items():
        (wt / handoff(name)).write_text(text)
    on = ticket.number if brief.on is None else brief.on
    prompt = f"/night-flow:{brief.skill} {on}" + (f"\n\n{brief.line}" if brief.line else "")
    answer = ask(ticket, with_rules(prompt, known), step.RUN, schema=step.SCHEMA)
    step.tidy(ticket)
    problem = shared_problem(step, answer, broken(wt, before, tests or {}))
    return Outcome(answer, problem or step.verify(ticket, before, answer))


def start_of(wt):
    """The commit a step's agent starts from, which its checks compare with: HEAD, or in a
    rebase the script started and left to the agent, the branch's head before it (#322)."""
    orig = wt / process.run("git", "rev-parse", "--git-path", "rebase-merge/orig-head", cwd=wt)
    return orig.read_text().strip() if orig.is_file() else head(wt)


def untouched(ticket):
    """The tidy(ticket) of a step whose agent leaves nothing to put back in its worktree.
    Every step has a tidy, run right after its agent, before any check (the rebase's aborts a
    rebase its agent left unfinished)."""


def undo_rewrites(ticket):
    """The tidy(ticket) of a step that only reads the code: what its test run rewrote in the
    tracked files of its worktree (a snapshot, a lockfile) is undone. A commit stays: its
    verify sees it."""
    process.run("git", "checkout", "--", ".", cwd=ticket.worktree)


def done_means_committed(kind, name):
    """The verify(ticket, before, answer) of a step whose done means it committed in the
    ticket's worktree since `before`: a problem of `kind`, naming the step's agent `name`, or
    None."""

    def verify(ticket, before, answer):
        if not committed(ticket.worktree, before):
            return Reason(kind, f"the {name} said done but made no commits")
        return None

    return verify


def keeps_tests(name, next_verify=None):
    """The verify(ticket, before, answer) of a fix step, which may add tests but not weaken the
    ones it found: a tests-changed problem, naming the step's agent `name`, when its commits
    since `before` changed or deleted a test file that existed where the ticket's own work
    starts (its `start`; with none, at `before`), or touched a CI workflow; else
    `next_verify`, if any. A skipped, loosened or deleted test would merge once CI is green;
    a test the ticket (or the night) added itself it may still fix."""

    def verify(ticket, before, answer):
        wt = ticket.worktree
        base = work_start(ticket, before)
        workflows = [f for f in changed_files(wt, before) if f.startswith(WORKFLOWS)]
        files = [f for f in edited_tests(wt, before) if held(wt, base, f)] + workflows
        if files:
            return Reason(
                "tests-changed",
                f"the {name} changed existing tests or CI workflows: {', '.join(files)}",
            )
        return next_verify(ticket, before, answer) if next_verify else None

    return verify


def work_start(ticket, before):
    """The commit the ticket's own work branched from: where its branch meets its `start`
    (after a rebase too), else `before` when it has no start or git can't find one."""
    if not ticket.start:
        return before
    r = process.try_run("git", "merge-base", "HEAD", ticket.start, cwd=ticket.worktree)
    return r.stdout.strip() if r.returncode == 0 else before


def shared_problem(step, answer, changed):
    """The checks every step shares, after its agent ran, in this order: the test
    writer's lines are intact (`changed` names the files whose lines aren't), and the agent
    didn't stop (a stop is of the step's KIND). A problem (a Reason), or None. No push needs
    no check: the agent's command line and the guard hook refuse it first."""
    status, message = answer.get("status"), answer.get("message", "")
    if changed:
        return Reason("tests-changed", f"the {step.NAME} changed the acceptance tests: {changed}")
    if status == TEST_WRONG:
        return Reason("test-wrong", f"the {step.NAME} says a test is wrong: {message}")
    if status not in step.DONE:
        return Reason(step.KIND, f"the {step.NAME} says {status}: {message}")
    return None


def committed(wt, before):
    """A step's agent made at least one commit in `wt` since `before`: a fact its verify checks."""
    return process.run("git", "rev-list", "--count", f"{before}..HEAD", cwd=wt) != "0"


# -- follow-ups: what an agent noticed outside its ticket (#118) ----------------------
def follow_ups(answer):
    """The well-formed follow-ups in an agent's answer: [{title, why}], each cut short. A
    missing or malformed list gives none; it never stops a ticket (#118)."""
    items = (answer or {}).get("followUps") if isinstance(answer, dict) else None
    out = []
    for x in items if isinstance(items, list) else []:
        title = x.get("title") if isinstance(x, dict) else None
        if isinstance(title, str) and title.strip():
            why = x.get("why") if isinstance(x.get("why"), str) else ""
            out.append({"title": " ".join(title.split())[:120], "why": " ".join(why.split())[:300]})
    return out


def follow_up_key(title):
    """A follow-up's title with case, spaces and end punctuation aside."""
    return re.sub(r"[\s.:;!]+$", "", " ".join(title.lower().split()))


def merged_follow_ups(found):
    """The open follow-ups from every agent, the same title once: [{title, why, tickets}], in
    the order first found. One a later run named in `resolved` is left out (#249), once that
    run's PR merged (#320)."""
    merged = {}
    for f in found:
        if "pending" in f:  # its PR hasn't merged (#320)
            continue
        if "resolved" in f:
            merged.pop(follow_up_key(f["resolved"]), None)
            continue
        key = follow_up_key(f["title"])
        m = merged.setdefault(key, {"title": f["title"], "why": f["why"], "tickets": []})
        if f["ticket"] not in m["tickets"]:
            m["tickets"].append(f["ticket"])
        m["why"] = m["why"] or f["why"]
    return list(merged.values())


def resolved(answer):
    """The follow-up titles an agent's answer says its change addressed (#249)."""
    items = (answer or {}).get("resolved") if isinstance(answer, dict) else None
    return [x for x in items if isinstance(x, str) and x.strip()] if isinstance(items, list) else []


def follow_up_line(f):
    """One follow-up as the report and the end box show it."""
    where = ", ".join(f"#{t}" if str(t).isdigit() else f"the {t} review" for t in f["tickets"])
    return f"{f['title']} ({where})" + (f": {f['why']}" if f["why"] else "")


def give_follow_ups(folder, lock, wt):
    """Before an agent run: the night's open follow-ups (in its NightFolder) into the
    worktree `wt`, for the agent to name those its change addressed (#249)."""
    md = wt / handoff("follow-ups")
    with lock:
        open_ = merged_follow_ups(folder.follow_ups())
    if open_:
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("".join(f"- {follow_up_line(f)}\n" for f in open_))
    elif md.exists():
        md.unlink()


def keep_follow_ups(folder, lock, n, step, answer):
    """The follow-ups an agent run for `step` (its run name) on ticket `n` noted, and those it
    resolved, kept in the night's folder for the report (#118). A resolved one is "pending"
    until the ticket's PR merges (#320). The field stays "role", as older nights'
    follow-ups.json have it."""
    found = [{"ticket": n, "role": step, "pending": t} for t in resolved(answer)]
    found += [{"ticket": n, "role": step, **f} for f in follow_ups(answer)]
    with lock:
        folder.add_follow_ups(found)
