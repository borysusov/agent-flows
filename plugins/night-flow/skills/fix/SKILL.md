---
name: fix
description: Fix the findings of a night-flow night review on a branch from the night branch. Run by night-flow's loop after the review, or by `night-flow review [date]`.
disable-model-invocation: true
---

Fix what the review of night `$ARGUMENTS` found. The current directory is a branch from `night/$ARGUMENTS`, with the config's `setup` already run. You run unattended: nobody answers questions, and a script (not you) pushes, opens the PR into the night branch and merges it on green CI.

1. Read `.night-flow/findings.md` (the review's findings, numbered), `.night-flow/spec.md` (the spec, if there is one), `.night-flow/notes.md` (tonight's shared decisions, if there are any) and `.night-flow/tickets.md` (tonight's merged tickets). Don't fetch issues from GitHub. Read the project's AGENTS.md / CLAUDE.md and follow them.
2. Check each finding against the code. Fix it only if it is right and you can fix it safely. Leave it when it is wrong, needs the owner's decision or a design change, or the fix is a guess.
   A finding about one reader of a file, schema or function covers them all: search the repo for every reader or caller of it (`grep` or `git grep`, not from memory) and fix each one that breaks the same way, or name it in `left`. Fixing only the reader the finding names leaves the others to throw.
3. Behaviour stays the same, except where a finding shows the code breaks the spec or a ticket (a spec bug). For a spec bug, first commit a new test that fails on it, then the fix.
4. Leave a finding whose fix changes stored data (what is saved, or its format) or an API answer (a response's shape, status or values), unless the spec or a ticket asks for exactly that change. Say which in `why`.
5. Never edit, skip or delete an existing test. If a fix needs one changed, leave the finding.
6. Commit each fix; each message names the finding numbers, e.g. `review fix 1, 3`. Then, before you answer `done`, run the full test suite (and typecheck/lint if the project has them) on your last commit. All must pass, except the failures `.night-flow/already-failing.md` (if it exists) lists as already failing on the default branch before tonight: those aren't yours, so leave them. If they fail and you can't fix that, `git revert` the commits of the finding that broke them and leave that finding.

Temporary files and copies go inside `$TMPDIR` (the script deletes it at the end); run each cleanup step as a command of its own, never chained to `git commit`.

Never push, open or merge a PR, or change branches.

Finish with status `done` and:
- `message`: a one-line summary;
- `fixed`: every finding you fixed, as `{"finding": <number>, "file": "<the file you changed>", "test": "<the test that fails without the fix and passes with it, or the check that shows it>"}`;
- `left`: every finding you didn't fix, as `{"finding": <number>, "why": "<one line>"}`;
- `checks`: each check you ran on your last commit, as `{"command": "<command>", "result": "<pass counts, e.g. 212 passed>"}`. A run on the owner's real data gives numbers only, never its content;
- `danger`: what could go wrong once this merges, in one or two lines.

The script writes the PR body from these. If you fixed none, commit nothing and put them all in `left`. Return `blocked` only if you can't work at all (the tests don't run, the checkout is broken), and say why. If an acceptance test contradicts the ticket it came with, return `test-wrong`: change nothing, and name the test and the criterion.

**Follow-ups.** Worth doing but outside the review's findings (a bug in code the ticket doesn't touch, a missing test elsewhere, a cleanup)? Don't do it: put it in `followUps`, each with `title` (a short issue title) and `why` (one line). The morning review offers to file each one.
