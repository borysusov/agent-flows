---
name: fix
description: Fix the findings of a night-flow night review on a branch from the night branch. Run by night-flow's loop after the review, or by `night-flow review [date]`.
disable-model-invocation: true
---

Fix what the review of night `$ARGUMENTS` found. The current directory is a branch from `night/$ARGUMENTS`, with the config's `setup` already run. You run unattended: nobody answers questions, and a script (not you) pushes, opens the PR into the night branch and merges it on green CI.

1. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. Among them: `findings.md` (the review's findings, numbered), `spec.md` (the spec), `notes.md` (tonight's shared decisions) and `tickets.md` (tonight's merged tickets). Read the project's AGENTS.md / CLAUDE.md and follow them.
2. Check each finding against the code. Fix it only if it is right and you can fix it safely. Leave it when it is wrong, needs the owner's decision or a design change, or the fix is a guess.
   A finding about one reader of a file, schema or function covers them all: search the repo for every reader or caller of it (`grep` or `git grep`, not from memory) and fix each one that breaks the same way, or name it in `left`. Fixing only the reader the finding names leaves the others to throw.
3. Behaviour stays the same, except where a finding shows the code breaks the spec or a ticket (a spec bug). For a spec bug, first commit a new test that fails on it, then the fix.
4. Leave a finding whose fix changes stored data (what is saved, or its format) or an API answer (a response's shape, status or values), unless the spec or a ticket asks for exactly that change. Say which in `why`.
5. Never edit, skip or delete a test, fixture or test config that was there before tonight, or change `.github/workflows/`; the test writers' lines stay as they are too. If a fix needs one changed, leave the finding.
6. Commit each fix; each message names the finding numbers, e.g. `review fix 1, 3`. Then, before you answer `done`, run the fast checks (lint, typecheck and the unit tests for the files you touched) on your last commit; CI runs e2e and the full suite on the PR. All must pass, except those already failing before tonight. If they fail and you can't fix that, `git revert` the commits of the finding that broke them and leave that finding.

Never push, open or merge a PR, or change branches.

Finish with status `done` and:
- `message`: a one-line summary;
- `left`: every finding you didn't fix, as `{"finding": <number>, "why": "<one line>"}`: the owner reads it in the night PR, and decides. None left: an empty list;
- only the fields of these three that your answer takes (an older night's does):
  - `fixed`: every finding you fixed, as `{"finding": <number>, "file": "<the file you changed>", "test": "<the test that fails without the fix and passes with it, or the check that shows it>"}`;
  - `checks`: each check you ran on your last commit, as `{"command": "<command>", "result": "<pass counts, e.g. 212 passed>"}`. A run on the owner's real data gives numbers only, never its content;
  - `danger`: what could go wrong once this merges, in one or two lines.

The script writes the PR body from these. If you fixed none, commit nothing and put them all in `left`. Return `blocked` only if you can't work at all (the tests don't run, the checkout is broken), and say why. If an acceptance test contradicts the ticket it came with, return `test-wrong`: change nothing, and name the test and the criterion. An answer that takes only `done`, `question` and `blocked` has no such status: leave that finding, naming the test and the criterion in its `why`, and fix the others.
