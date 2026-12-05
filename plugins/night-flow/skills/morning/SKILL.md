---
name: morning
description: Morning review of a night-flow night - the report (merged, stopped, cost) and the review of the whole night branch. Use when the owner says "morning", "review the night", or runs /night-flow:morning [date].
disable-model-invocation: true
---

Show the night `$ARGUMENTS` (a date like 2026-12-04; empty = the latest night) to the owner.

1. Run `night-flow report $ARGUMENTS` (it is on PATH via this plugin's `bin/`). Show it as is. Take `<date>` from its title.
2. The report ends with a `## Review` section when the night's review ran (at the end of the night). If it is missing, run `night-flow review <date>` (a few minutes; it reviews the night branch and prints the report again) and show that.
3. For each stopped ticket, read its issue comment and say in one line what the owner has to decide.
4. Finish with: merged count, stopped count, total cost, worst finding per axis. Answer the owner's questions about findings by reading the code at `origin/night/<date>`.

Then offer to open the PR `night/<date>` → `main`. Never merge it: the owner does.
