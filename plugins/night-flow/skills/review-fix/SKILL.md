---
name: review-fix
description: Fix the ticket review's findings on one night-flow ticket's branch, before its push. Run by night-flow's loop after a ticket review with findings.
disable-model-invocation: true
---

Fix what the ticket review found in ticket #$ARGUMENTS's change. The current directory is the ticket's worktree, with the config's `setup` already run. You run unattended: nobody answers questions, and a script (not you) pushes the branch.

1. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. A reviewer read this ticket's change and found the problems numbered in `review-findings.md`. What this branch is for: the ticket in `ticket.md`, the spec in `spec.md` and tonight's shared decisions in `notes.md`.
2. Fix each finding that is right: find the cause and fix it on this branch, run the fast checks, then commit. If none is right, commit nothing and say why in your message: a second review decides.
3. Never edit, skip or delete a test, fixture or test config that was there before this ticket began, or change `.github/workflows/`; the test writer's lines in `protected-tests.md` stay as they are too. Tests this ticket added you may fix, and new ones add. Do not push.
   With `review-gate.md` among your handoff files, that rule is the review gate's instead: you may change a test the test writer wrote, a test from before this ticket or a check config only when a finding needs it and the check stays as strict, in a commit whose message says why; the next review judges it. A change to `.github/workflows/` still stops the ticket.
4. If a fix changes what the PR body in `.night-flow/pr.md` says, update that file to match the code (it is git-ignored: don't commit it); night-flow publishes it.

If the cause is outside this branch's work (another ticket's code, the CI setup, a flaky service) or needs its own ticket, change nothing and return status `blocked` with the cause.

If your answer takes `left`, give every finding you didn't fix there, as `{"finding": <its number in review-findings.md>, "why": "<one line>"}`: when the ticket still merges, the owner reads it in the night PR, and decides. None left: an empty list.

With `owner-notes.md` among your handoff files, answer that whole list in `notes` as it stands after your work, one line each: keep what still holds, merge what says the same, drop what is moot.
