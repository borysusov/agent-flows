# Risk split of a night's diff

Every hunk goes in one of two buckets: **read these lines** (risky) or **routine**. The unit is a **hunk** of `git diff night-start-<date>..origin/night/<date>` (run `git fetch origin --tags night/<date>` first): the lines that go into `main` if the owner merges.

## What the night already recorded

Build the split from these, in the report and the night folder's `events.jsonl` (for a night the old code ran, [v1-night.md](v1-night.md) says where each one is).

- **Ticket of a hunk**: each merged ticket's PR, in the report's `## Tickets`; the night's own, in `## The night review` (`The night fix merged`, `CI fix on the night PR merged`). `gh pr view <pr> --json files` names the files each one changed. A hunk in a file two PRs changed names both tickets.
- **Scope**: what the ticket asks for, from `gh issue view <n>`, and the spec's `## night-flow notes` comment, if there is one.
- **Acceptance tests**: the test files the ticket's PR adds or changes.
- **Coverage**: the night review's findings about a criterion with no test.
- **Findings**: the night review's, with `file:line`, and which its fix left, in `## The night review`; those a ticket's fix left, under that ticket; each ticket review's, in `events.jsonl`: the `findings` of each `reviewed` event (a later one has those that still stood).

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
- **untested**: code behind a criterion with no test, or a new branch that no test in the diff reaches.
- **out of scope**: a change the ticket doesn't ask for.

In doubt, it is risky: a problem found later in "routine" is the costly miss.

## Check each flag

Before a hunk goes in **read these lines**, check that its reason is real: read the data, test or caller that would make it so, at `origin/night/<date>`. For example:

- **data**: a changed limit, format or rule reaches stored data only if such data exists. Read the files or fixtures it applies to; if none is affected, it is harmless.
- **tests weakened**: compare the old and new test. A test that checks the same rule through equivalent data, or a renamed one, is not weaker.
- **public API**: search for what reads it (`git grep`); a name no other program or file reads is not public.

A flag you can show is harmless goes to **routine**, with one line saying what you read and why it is harmless. A flag you can't show is harmless stays risky.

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
- `<file>:<start>-<end>` #<ticket> — checked <category>: <what you read, and why it is harmless>
~~~

Risky hunks most severe first. Routine one line per file, plus one line per checked flag.
