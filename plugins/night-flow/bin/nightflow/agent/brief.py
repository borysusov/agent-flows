"""A step's brief: what its agent is given, from its files in the worktree to its prompt."""

import dataclasses

from ..core import handoff


@dataclasses.dataclass(frozen=True)
class Brief:
    """What a step's agent is given: a step passes only what differs from its skill alone on
    the ticket.

    Who writes each handoff file (C6): a file only this step's agent reads is in its
    `handoffs`, written from the facts its brief() takes, so a step's brief shows its inputs.
    The ticket's own files, which every later agent on it may read, have one owner,
    TicketFiles: ticket.md, spec.md, notes.md, tonight.md, already-failing.md,
    protected-tests.md, changed-tests.md and test-answer.md (written from the test writer's
    answer, after its run, so no brief can). review-findings.md is in the handoffs of the two
    steps that read it: the review fix's brief writes the findings it may fix, the second
    ticket review's all of them; the first ticket review's removes it.

    `line` stays: the rebase's names facts its skill reads from the prompt (the branch, what it
    is rebased onto, the files it stopped on), and the others point at their handoff in one
    sentence. Moving them to files would change the skills, not only the script."""

    skill: str  # the night-flow skill it runs
    line: str = ""  # one more line of instructions after it, if any
    # {handoff name: text} the script writes in the worktree first; None removes that file, a
    # leftover of an earlier run this one must not read
    handoffs: dict = dataclasses.field(default_factory=dict)
    on: object = None  # what the skill runs on: the ticket's number when None, else a night's date


# prep's notes on one ticket: a comment on it starting with TICKET_NOTES, which reaches its
# agents in ticket.md, with a DOCS_LINE (the repo docs it needs, #421) and an ALLOWED_CHECK line
# per check that may start a server (#418), and an OWNER_CHECK line per check only the owner
# runs, which the night PR's checklist lists (#450). The prep skill writes this form.
TICKET_NOTES = "## night-flow ticket notes"
DOCS_LINE = "Docs:"
ALLOWED_CHECK = "Allowed check:"
OWNER_CHECK = "Owner check:"  # github/issues.py's OWNER reads it


# what every night agent shares, added once to each prompt (#208): its skill says the rest
NIGHT_RULES = f"""Rules for every night-flow agent:
- Read the ticket and its context from the files night-flow wrote in `.night-flow/` \
(`.night-flow/ticket.md`, `.night-flow/spec.md`, `.night-flow/tonight.md`, \
`.night-flow/notes.md`, `.night-flow/tickets.md`, each if it exists), and each doc a `{DOCS_LINE}` \
line there names. Don't fetch issues from GitHub.
- Follow the repo's checks and coding rules (its AGENTS.md, CLAUDE.md, linters, tests). \
night-flow claims issues, writes `Closes` and its own attribution line, and publishes, so \
skip the repo's PR procedure (assets branches, PR monitors, claiming, attribution lines): \
your PR text ends with your own last line of content.
- Run fast checks only (lint, types, the unit tests for the files you touched). CI runs e2e and \
the full suite on the PR and is the judge: never run them yourself, and start no server for \
them (tickets run at once, and their servers would fight over ports). An `{ALLOWED_CHECK}` \
line in `.night-flow/ticket.md` wins over this rule for its check: run it as written, the \
server it needs included, and stop that server when the check ends.
- A check your ticket needs that you can't run: stop as `blocked`, naming the check and what \
it needs. An `{OWNER_CHECK}` line names a check only the owner runs, in the morning: it is \
neither yours to run nor a reason to stop.
- Run every check in the foreground and wait for it to finish, even a slow one: never run it \
in the background, and never end your turn while a background command is still running. A \
turn that ends early ends your run, and your work with it.
- Checks listed after these rules as failing in the default branch's last CI run (also in \
`.night-flow/already-failing.md`) already failed before tonight. Those failures aren't yours: \
don't fix them, don't stop on them, and don't count them as findings; name them as already \
failing where you give the test results.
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


def write_brief(brief, ticket, known=""):
    """Write `brief`'s handoffs into `ticket`'s worktree; return its agent's prompt: the skill
    on what it runs on, its one more line, the rules every night agent shares, and `known`."""
    for name, text in brief.handoffs.items():
        path = ticket.worktree / handoff(name)
        if text is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(text)
    on = ticket.number if brief.on is None else brief.on
    prompt = f"/night-flow:{brief.skill} {on}" + (f"\n\n{brief.line}" if brief.line else "")
    return with_rules(prompt, known)
