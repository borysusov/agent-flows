---
name: morning
description: Morning review of a night-flow night - the report (merged, stopped, cost) and a review of the whole night branch diff. Use when the owner says "morning", "review the night", or runs /night-flow:morning [date].
disable-model-invocation: true
---

Review the night `$ARGUMENTS` (a date like 2026-12-04; empty = the latest night).

1. Run `night-flow report $ARGUMENTS` (it is on PATH via this plugin's `bin/`). Show it as is. Take `<date>` from its title.
2. `git fetch origin --tags`, then confirm `night-start-<date>` and `origin/night/<date>` resolve and the diff between them is non-empty.
3. Review `night-start-<date>..origin/night/<date>`:
   - If the `code-review` skill is available, add a throwaway worktree (`git worktree add --detach <tmp> origin/night/<date>`), call the skill there with fixed point `night-start-<date>`, then remove the worktree. The spec is the tickets referenced in the commits.
   - Otherwise review it yourself on two separate axes: **Standards** (the repo's documented rules) and **Spec** (each merged ticket: missing, wrong, or unasked-for behaviour; quote the ticket).
4. For each stopped ticket, read its issue comment and say in one line what the owner has to decide.
5. Finish with: merged count, stopped count, total cost, worst finding per axis.

Then offer to open the PR `night/<date>` → `main`. Never merge it: the owner does.
