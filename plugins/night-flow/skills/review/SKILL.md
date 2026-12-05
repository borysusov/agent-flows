---
name: review
description: Review a whole night-flow night branch on two axes, standards and spec. Run by night-flow's loop at the end of the night, or by `night-flow review [date]`.
disable-model-invocation: true
---

Review the night `$ARGUMENTS`. The current directory is a throwaway checkout of `night/$ARGUMENTS`; `night-start-$ARGUMENTS` marks where the night began. You run unattended: nobody answers questions. Change no files, commit nothing, push nothing.

1. `git fetch origin --tags`, then confirm `night-start-$ARGUMENTS` resolves and `git diff night-start-$ARGUMENTS..HEAD` is non-empty.
2. The spec is `.night-flow/spec.md` (the parent issue, if the tickets have one) and the merged tickets in `.night-flow/tickets.md` (the issues plus comments from people with write access). Don't fetch issues from GitHub.
3. If the `code-review` skill is available, call it here with fixed point `night-start-$ARGUMENTS` and that spec. Otherwise review the diff yourself on two separate axes:
   - **Standards**: the repo's documented rules (AGENTS.md, CLAUDE.md, coding standards, lint config).
   - **Spec**: for each ticket, missing, wrong or unasked-for behaviour. Quote the ticket.
4. Look hardest where tickets meet: two tickets merged on the same night were never tested together until this branch.

Finish with status `done` and, as the message, the review in Markdown: findings per axis, most severe first, each with `file:line`, the ticket number and why it matters, then one line with the worst finding per axis. No findings on an axis: say so in one line.
