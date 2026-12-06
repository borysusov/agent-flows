# Retro of a night

Every stop, finding and failed run of the night is a **lesson**. Turn each into a proposed change to this repo's agent **environment** (its checks, rules and docs), so tomorrow's agents don't repeat the mistake. You propose; you change nothing, file nothing. Your brief gives the state folder, the night's report, and what the owner found this morning.

1. **Read the lessons**, in the state folder:
   - stops: each stopped ticket's `reason` and its `kind` in `results.json`, and `_night.stops` with their kinds in `_night.kinds`. A kind is a short tag (`ci`, `gate`, `rebase`, `tests-changed`, `test-wrong`, `closed`, `changed-by-person`, …), the same as the report's Gaps use; sort by it, not by the reason's words. A night from before kinds has none: read the reason's words instead;
   - ticket reviews: each ticket's `review` (the findings its fix try had to fix) and `reviewAfterFix` (those that still stopped it);
   - the night review: the findings in `review.md`, and in `fix.json` which ones its fix left and why;
   - red gates and CI: the `night.log` lines tagged `[gate]`, `[ci]` and `[rebase]` after the time (`22:05:00 [ci] #3 CI red …`). A night from before tags has none: the `gate ... failed`, `CI red` and `rebase conflict` lines;
   - runs: in `runs/*.json`, an `is_error`, the `permission_denials`, and a `total_cost_usd` or `num_turns` far above the night's others. A run's transcript is `~/.claude/projects/*/<session_id>.jsonl`, if it is still on this machine: read it only for a run that holds a lesson;
   - what the owner found or asked about this morning.

   Done when each lesson has its evidence: a ticket number, a `file:line`, a log line or a run file.
2. **Read the environment** before proposing: AGENTS.md / CLAUDE.md, the coding standards file, the lint and typecheck config, the CI workflows, the package or build scripts, the hooks (`.claude/settings.json`, pre-commit). A check that already exists but is not wired into CI, or is broken, is the finding, not a new check. A repo whose CI runs no lint, typecheck or tests is a finding of its own.
3. **Pick the change** for each lesson: the first category that would have stopped it.
   - **Automated check**: a mechanical mistake (a fixed pattern, a banned API, an import shape, a file in the wrong place, a test the agent could have run): a lint rule, a test, a CI job, a pre-commit or Claude Code hook. Prefer this whenever it fits.
   - **Coding standards**: a judgement call the reviewer missed (consistency across files, the surrounding style): a rule in the coding standards file. The reviews read it; the implementer doesn't need it.
   - **Navigation**: an agent searched long for a file or edited the wrong one: a one-line pointer in AGENTS.md.
   - **Information access**: an agent lacked a fact (a question the docs could answer, a denied tool, a log it couldn't see): a doc, a script, a permission.
   - **Tool economy**: an expensive run spent on lookups: a script or a cheaper command.
   - **AGENTS.md and no-ops**: steering text that belongs in a check or the standards, or that changes nothing: move or delete it.

   A lesson about night-flow itself (prep, the script, its skills) is not this repo's. If the report has a `## Gaps` section, it already lists those: skip them. If it doesn't, list them last, apart, one line each with evidence.

   Done when every lesson has one proposal or one night-flow line.
4. **Return the proposals**, most severe first, several lessons with one cause as one proposal, a ready ticket title each:

   ~~~
   1. <the lesson, one line> — <evidence>
      Change: <category>: <what to add or change, in which file>
      Ticket: <a ready issue title>
   ~~~

   No lessons: say so in one line.
