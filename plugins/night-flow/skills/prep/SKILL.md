---
name: prep
description: Evening gate for a night-flow night - read the spec and tickets, grill the owner on what's open, check every ticket, plan shared code first, and label tonight's set. Use when the owner says "prep the night" or runs /night-flow:prep.
disable-model-invocation: true
---

Prepare tonight's night-flow run for the repo in the current directory, together with the owner. The night builds only the tickets you label `night-flow:tonight` here, and nobody will answer its agents' questions, so everything open gets settled now. Change no code.

1. **Read.** `.night-flow.json` (the night's label defaults to `night-flow:tonight`). The candidates are the open issues labelled `ready-for-agent`: `gh issue list --label ready-for-agent --state open --limit 500 --json number,title,body,labels`. For each, `gh issue view <n> --json comments,blockedBy,parent`. Read each spec they belong to (the parent issue), the project's AGENTS.md / CLAUDE.md and ADRs, and enough of the code to know which files each ticket will touch. A spec is never a ticket: it must not get `night-flow:tonight`.
2. **Check every ticket** and note what's wrong:
   - small and atomic: one behaviour, fits one agent's context;
   - acceptance criteria a test can check, and the interface to test them through (the night's test writer needs both);
   - nothing open: no decision left to the owner, no contradiction with the spec, other tickets, existing tests or the code;
   - no one-way door: no architecture change, new ADR, hard-to-revert schema or data migration, public API break. Those need a human: offer to label them `ready-for-human` and leave them out of tonight;
   - shared code: new code two or more tickets tonight need (an error class, a lookup, a data shape, a convention). With behaviour of its own, propose a prefactor ticket the others are "blocked by". With none (an error class, a type), fold it into the first ticket that uses it, and the others are "blocked by" that ticket;
   - missing "blocked by" between tickets that build on each other.
3. **Grill the owner** on everything step 2 found open. If the `grilling` skill is available, call it, with the open points as the plan to grill; otherwise ask one question at a time, with your recommended answer first. Keep going until every point is settled or the owner drops the ticket.
4. **Write it down.** Post each answer as a comment on its issue (`gh issue comment <n> --body ...`): the night shows agents comments from people with write access. Never edit an issue's text: a ticket whose text changes after the night starts is stopped. On the owner's OK: create the prefactor tickets (Matt's `to-tickets` issue template, same parent, `ready-for-agent`), comment on each ticket that a folded prefactor goes into, and add the "blocked by" links (`gh api --method POST repos/<owner>/<repo>/issues/<n>/dependencies/blocked_by -F issue_id=<blocker database id>`).
5. **Notes.** Write tonight's shared decisions, about 12 lines, as one comment on each spec issue whose first line is exactly `## night-flow notes`: the conventions, the shared errors (name, file, how the API and CLI show them), what a missing record returns, where shared lookups live. Every agent of a ticket under that spec reads it as `.night-flow/notes.md`; the latest such comment wins, so post a new one to change it. Show it to the owner before posting.
6. **Lanes.** Tickets that touch the same files or area go in one lane (`lane:<area>`) and run one after another; separate areas run in parallel. Show a table: ticket, lane, the files that decided it.
7. **Tonight's set.** Show the final list: each ticket in or out, and why. On the owner's OK: `gh label create night-flow:tonight --force` and `gh label create lane:<area> --force`, then `gh issue edit <n> --add-label night-flow:tonight --add-label lane:<area>` for each ticket in (removing any other `lane:*` label), and `--remove-label night-flow:tonight` from anything left out.
8. Finish with the command to start the night in a terminal at the repo root: `caffeinate -i <dir>/night-flow start`, where `<dir>` is the directory of `command -v night-flow`.
