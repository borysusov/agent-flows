---
name: ci-fix
description: Fix the required CI checks that stayed red on one night-flow branch (an Actions check after a re-run). Run by night-flow's loop while a PR waits for CI.
disable-model-invocation: true
---

Fix the red CI checks on the branch for `$ARGUMENTS` (a ticket number, or `night` for the night fix, or for a branch from the night branch when its PR into the default branch is red). The current directory is the branch's worktree, with the config's `setup` already run. You run unattended: nobody answers questions, and a script (not you) pushes the branch.

1. The line after this skill names the required CI checks that failed on this branch (an Actions check also after a re-run); the failing logs of Actions checks are in `.night-flow/ci.log`. A commit status or another app's check has no log there: find its cause from its name and the branch.
2. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. What this branch is for: the ticket in `ticket.md`, or for the night branch tonight's merged tickets in `tickets.md` and the night review's findings in `findings.md`; the spec in `spec.md` and tonight's shared decisions in `notes.md`. `.night-flow/review-findings.md` holds the ticket review's findings, for context: the branch already passed a second review of them.
3. Find the cause and fix it on this branch: run the fast checks, then commit.
4. Never edit, skip or delete a test, fixture or test config that was there before this branch's work began, or change `.github/workflows/`; the test writer's lines in `protected-tests.md` stay as they are too. Tests this branch added you may fix, and new ones add. Do not push.
   With `review-gate.md` among your handoff files, that rule is the review gate's instead: you may change a test the test writer wrote, a test from before this branch's work or a check config only when the failure needs it and the check stays as strict, in a commit whose message says why; a delta review of your commits judges it. A change to `.github/workflows/` still stops the ticket. Your answer then takes only `done`, `question` and `blocked`, so a test that contradicts the ticket is one you fix this way, its commit message naming the criterion.

Without `review-gate.md` among them: if the only red checks are tests listed in `.night-flow/protected-tests.md` and such a test contradicts the ticket, change nothing and return status `test-wrong`, naming the test and the ticket criterion it contradicts. The test writer answers once; if CI is still red after that, you run again with its answer in `.night-flow/test-answer.md`. A second `test-wrong` stops the ticket for the owner. For `night` there is no test writer: `test-wrong` stops the fix.

If the cause is outside this branch's work (another ticket's code, the CI setup, a flaky service) or needs its own ticket, change nothing and return status `blocked` with the cause.

With `owner-notes.md` among your handoff files, answer that whole list in `notes` as it stands after your work, one line each: keep what still holds, merge what says the same, drop what is moot.
