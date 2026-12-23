# A night the old code ran

Before 0.13.0, or with `--v1` since, the old code ran the night. Its folder is `~/.night-flow/<owner>-<repo>/<date>/`, and it keeps other files. Where this page is silent, the steps hold as they are.

**Commands.** `night-flow report --v1 <date>`, `night-flow review --v1 <date>` and `night-flow start --v1 --resume`, in place of those without `--v1`.

**The report** has the date in its title, and other sections:

- Its first line says whether `night/<date>` is on the default branch yet, with its PR. When the review left findings for the owner, `don't merge yet, the review left N finding(s) for you to decide` comes before it: say that first, and walk the owner through each finding marked `left` under `## Review findings`. There is no `## Can you merge?`.
- `## Review` holds the night review. A night with nothing merged has no `## Review`: that is normal. If something merged and it is missing, run `night-flow review --v1 <date>`, which prints the report again.
- A `Page:` line names `report.html`, the night on one page: offer to open it (`open <path>` on macOS). After `morning.md` and `morning-risk.md` are written, run `night-flow report --v1 <date>` once more: it adds both to that page.
- `## Gaps` already lists the lessons about night-flow itself: the retro skips them.

**Issues.** A merged ticket's issue closed as it merged, before its code is on the default branch. When the owner drops the night, offer to reopen them: on their OK, `gh issue reopen <n> --comment "The night of <date> was dropped: its change never reached <default>."` for each merged ticket, the first, then the rest. A stopped ticket's comment is on its issue. The night PR's description has the owner's checklist of by-hand checks.

**The files**, for [risk.md](risk.md) and [retro.md](retro.md):

| To find | Read |
|---|---|
| a ticket's PR, its acceptance tests, why it stopped | `pr`, `tests`, `reason` and `kind` in `results.json` |
| why the night stopped | `_night.stops` in `results.json`, each a `{text, kind}` |
| a ticket review's findings | `review` in `results.json` (what its fix had to fix), `reviewAfterFix` (what still stood) |
| the night review, and items with "no test" | `review.md` |
| the night fix's PR, what it left and why | `fix.json` |
| red CI and conflicts | `night.log`, the lines tagged `[ci]` and `[rebase]` after the time |
| an agent run | `runs/*.json`: `is_error`, `permission_denials`, `total_cost_usd`, `num_turns`; its transcript is `~/.claude/projects/*/<session_id>.jsonl` |
