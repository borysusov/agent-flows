---
name: prep
description: Evening prep for a night-flow night - check tonight's tickets, ask the owner what's unclear, propose lanes, then show the start command. Use when the owner says "prep the night" or runs /night-flow:prep.
disable-model-invocation: true
---

Prepare tonight's night-flow run for the repo in the current directory, together with the owner. Change no code. Tonight nobody will answer the agents' questions, so ask them now.

1. Read `.night-flow.json` (the label defaults to `ready-for-agent`). List tonight's tickets: `gh issue list --label <label> --state open --json number,title,body,labels`, and for each `gh issue view <n> --json comments,blockedBy`. Read the project's AGENTS.md / CLAUDE.md and enough of the code to know which files each ticket will touch.
2. Check each ticket as a reviewer who won't be around tonight:
   - acceptance criteria a test can check, and the interface to test them through (the night's test writer needs both);
   - contradictions with other tickets, existing tests or the code;
   - decisions only the owner can make;
   - tickets that build on each other but have no "blocked by" between them.
3. Ask the owner all questions at once, numbered and grouped by ticket. Post each answer as a comment on its issue (`gh issue comment <n> --body ...`): the night reads comments from people with write access. Never edit an issue's text: a ticket whose text changes after the night starts is stopped. For a ticket the owner can't settle tonight, offer to remove its label. For a missing "blocked by", tell the owner which one to add in GitHub.
4. Propose lanes. Tickets that touch the same files or area go in one lane (`lane:<area>`) and run one after another; separate areas run in parallel. Show a table: ticket, lane, the files that decided it. On the owner's OK: `gh label create lane:<area> --force`, then `gh issue edit <n> --add-label lane:<area>` (and `--remove-label` for any other `lane:*` label it had).
5. Finish with a one-line summary per ticket (ready / label removed) and the command to start the night in a terminal at the repo root: `caffeinate -i <dir>/night-flow start`, where `<dir>` is the directory of `command -v night-flow`.
