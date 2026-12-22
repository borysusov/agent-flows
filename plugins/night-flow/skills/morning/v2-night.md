# A `--v2` night

A night started with `night-flow start --v2` keeps other files than the steps name. Its folder is `~/.night-flow/<owner>-<repo>/v2-<date>/`, and `<date>` is the folder's name without `v2-`, such as `2026-12-04` or `2026-12-04-2`. There is no `results.json`, `review.md`, `fix.json`, `night.log`, `runs/` or `report.html`: read `report.md` and `events.jsonl` in their place.

**Commands.** `night-flow report --v2 <date>`, `night-flow review --v2 <date>` and `night-flow start --v2 --resume`, in place of those without `--v2`. The report has no `Page:` line and takes in no morning notes: write `morning.md` and `morning-risk.md`, and run nothing after them.

**The report.** `## Can you merge?` comes first and says yes, or no with each reason: a finding left unfixed needs the owner's decision. A night that merged something and then stopped early skipped its review and its PR: offer `night-flow review --v2 <date>`, which runs both. After it the answer can be yes, and `## Tickets` still says that the night stopped and which tickets didn't start. `## Your decision`, when it is there, is a question the night review asks. `## The night review` holds its findings, what fixed them, and each one left with its reason. Without that section in a night that merged something, the review didn't run.

**Issues.** A merged ticket's issue stays open until the owner merges the night PR, whose body says `Closes #<n>`. So a dropped night has no issue to reopen.

**The events.** `events.jsonl` has one JSON object per line: `at`, `ticket` (a number, or `night`), `event`, and what that event says. An agent run's event has its `cost` in USD, and its `notes` when it gave some.

| To find | Read |
|---|---|
| how a ticket ended | `merged` (its `pr`), `stopped` (its `words`), `not started` (its `why`) |
| why the night stopped | the `night`'s own `stopped` (its `words`) |
| a ticket review's findings | each `reviewed` (its `findings`); a later one has those that still stood |
| what a review fix left | `review fix done` (its `left`, each with `why`) |
| the night review and its fix | `night review agent done` (its `findings`), `night fix agent done` (its `left`), `night fix merged` (its `pr`) |
| red CI | `CI re-run`, `CI red`, `night PR red` (their `checks`) |
| conflicts | `rebased` (its `conflicts`) |
| waits and runs done again | `waiting` (its `words` and `seconds`), `agent run again` |

A ticket's acceptance tests are the test files its PR adds. An agent's transcript is in `~/.claude/projects/*v2-<date>-wt-<n>/`, if it is still on this machine: read it only for a run that holds a lesson. An error night-flow didn't plan for is in `traceback.txt`; it is a lesson about night-flow itself.
