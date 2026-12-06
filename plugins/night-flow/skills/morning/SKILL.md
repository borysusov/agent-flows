---
name: morning
description: Morning review of a night-flow night - the report (merged, stopped, cost), the night's diff split into risky lines and routine, the review of the whole night branch, and a retro that proposes checks so the night's mistakes don't repeat. Use when the owner says "morning", "review the night", or runs /night-flow:morning [date].
disable-model-invocation: true
---

Show the night `$ARGUMENTS` (a date like 2026-12-04; empty = the latest night) to the owner. Their attention is the scarce part: point it at the lines that need it.

The night's **state folder** is `~/.night-flow/<owner>-<repo>/<date>/` (`<owner>/<repo>` from `gh repo view --json nameWithOwner`). It holds `results.json` (per ticket: `status`, a stop's `reason`, `pr`, `tests` (the acceptance test files), `review` (the ticket review's findings) and `reviewAfterFix` (those still standing after its fix try); `_night.stops`), `review.md`, `fix.json` (the night review's findings, its fix PR, and which findings it left), `night.log`, and `runs/<ticket>-<kind>-<time>.json`, one per `claude -p`.

1. Run `night-flow report $ARGUMENTS` (it is on PATH via this plugin's `bin/`). Show it as is. Take `<date>` from its title.
2. The report ends with a `## Review` section when the night's review ran (at the end of the night). If it is missing, run `night-flow review <date>` (a few minutes; it reviews the night branch and prints the report again) and show that.
3. For each stopped ticket, read its issue comment and say in one line what the owner has to decide.
4. Say in one line: merged count, stopped count, total cost, worst finding per axis.
5. **Risk.** Split the night's diff into "read these lines" and "routine" as [risk.md](risk.md) says. Show it, and save it as `morning-risk.md` in the state folder, so a problem found later can be checked against the bucket it was in. Done when every hunk of the diff is in exactly one bucket.
6. Answer the owner's questions by reading the code at `origin/night/<date>`.
7. **Retro.** When the owner is done reviewing, run a subagent on [retro.md](retro.md) (give it that file's path, the state folder, and what the owner found or asked this morning), so the night's logs stay out of this session. Show its proposals. File only the ones the owner OKs, as issues in this repo: the lesson and its evidence, the change, and when it is done. Create the first, show its link, then the rest. Apply none of them yourself.

Then offer to open the PR `night/<date>` → `main`. Never merge it: the owner does.
