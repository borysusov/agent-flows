# Retro of a night

Every stop, finding and failed run of the night is a **lesson**. Turn each into a proposed change to this repo's agent **environment** (its checks, rules and docs), so tomorrow's agents don't repeat the mistake. You propose; you change nothing, file nothing. Your brief gives the night folder, the night's report, and what the owner found this morning.

1. **Read the lessons**, in the night folder's `events.jsonl` (for a night the old code ran, [v1-night.md](v1-night.md) says where each one is). It has one JSON object per line: `at`, `ticket` (a number, or `night`), `event`, and what that event says. An agent run's event has its `cost` in USD, and its `notes` when it gave some.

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

   Also a run whose `cost` is far above the night's others, and what the owner found or asked about this morning. An agent's transcript is in `~/.claude/projects/*v2-<date>-wt-<n>/`, if it is still on this machine: read it only for a run that holds a lesson. An error night-flow didn't plan for is in the night folder's `traceback.txt`: a lesson about night-flow itself.

   Done when each lesson has its evidence: a ticket number, a `file:line`, an event or a transcript.
2. **Read the environment** before proposing: AGENTS.md / CLAUDE.md, the coding standards file, the lint and typecheck config, the CI workflows, the package or build scripts, the hooks (`.claude/settings.json`, pre-commit). A check that already exists but is not wired into CI, or is broken, is the finding, not a new check. A repo whose CI runs no lint, typecheck or tests is a finding of its own.
3. **Pick the change** for each lesson: the first category that would have stopped it.
   - **Automated check**: a mechanical mistake (a fixed pattern, a banned API, an import shape, a file in the wrong place, a test the agent could have run): a lint rule, a test, a CI job, a pre-commit or Claude Code hook. Prefer this whenever it fits.
   - **Coding standards**: a judgement call the reviewer missed (consistency across files, the surrounding style): a rule in the coding standards file. The reviews read it; the implementer doesn't need it.
   - **Navigation**: an agent searched long for a file or edited the wrong one: a one-line pointer in AGENTS.md.
   - **Information access**: an agent lacked a fact (a question the docs could answer, a denied tool, a log it couldn't see): a doc, a script, a permission.
   - **Tool economy**: an expensive run spent on lookups: a script or a cheaper command.
   - **AGENTS.md and no-ops**: steering text that belongs in a check or the standards, or that changes nothing: move or delete it.

   A lesson about night-flow itself (prep, the script, its skills) is not this repo's: list them last, apart, one line each with evidence.

   Done when every lesson has one proposal or one night-flow line.
4. **Return the proposals**, most severe first, several lessons with one cause as one proposal, a ready ticket title each:

   ~~~
   1. <the lesson, one line> — <evidence>
      Change: <category>: <what to add or change, in which file>
      Ticket: <a ready issue title>
   ~~~

   No lessons: say so in one line.
