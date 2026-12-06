# Risk split of a night's diff

Every hunk goes in one of two buckets: **read these lines** (risky) or **routine**. The unit is a **hunk** of `git diff night-start-<date>..origin/night/<date>` (run `git fetch origin --tags night/<date>` first): the lines that go into `main` if the owner merges.

## What the night already recorded

Build the split from these, in the state folder and the report.

- **Ticket of a hunk**: each merged ticket's `pr` in `results.json`, and the review fix's `pr` in `fix.json`. `gh pr view <pr> --json files` names the files each one changed. A hunk in a file two PRs changed names both tickets.
- **Scope**: what the ticket asks for, from `gh issue view <n>`, and the spec's `## night-flow notes` comment, if there is one.
- **Acceptance tests**: each ticket's `tests` in `results.json`.
- **Coverage**: the night review's testing items marked "no test", in the report's `## Review`.
- **Findings**: the night review's, with `file:line`, in the report; which its fix left, in `## Review findings`; each ticket review's, in `results.json`: `review` (the findings its fix try had to fix) and `reviewAfterFix` (those that still stood).

## Read these lines

A hunk is risky if any of these holds. Its reason line names the first that does, and the evidence.

- **flagged**: a finding points at it, or the review fix left one there.
- **tests weakened**: a test deleted or skipped, an assertion removed or loosened, an expected value changed.
- **data**: schema, migrations, stored file formats, deleting or rewriting stored records, backups.
- **auth**: sign-in, sessions, tokens, permissions, secrets, input that crosses a trust boundary.
- **money**: prices, payments, balances, rounding.
- **concurrency**: threads, locks, async ordering, retries, caches, shared state.
- **public API**: exported names, CLI flags and output, HTTP routes and payloads, config keys, anything another program reads.
- **dependency**: a new or upgraded package. Show the manifest line, not the lockfile.
- **untested**: code behind a "no test" item, or a new branch that no test in the diff reaches.
- **out of scope**: a change the ticket doesn't ask for.

In doubt, it is risky: a problem found later in "routine" is the costly miss.

## Routine

Everything else: renames, formatting, docs, tests added for new code, code the ticket asks for that has tests and touches none of the above.

## Output

~~~
## Read these lines (<k> hunks)
1. `<file>:<start>-<end>` #<ticket> — <category>: <reason, one line>
   ```diff
   <the hunk>
   ```

## Routine (<m> files)
- `<file>` #<ticket> — <what changed, a few words>
~~~

Risky hunks most severe first. Routine one line per file.
