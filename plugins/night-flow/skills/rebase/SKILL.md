---
name: rebase
description: Resolve the conflicts of one night-flow branch's rebase onto the night branch. Run by night-flow's loop when a branch's rebase conflicts.
disable-model-invocation: true
---

Rebase the branch for `$ARGUMENTS` (a ticket number, or `night` for the fix of the night review's findings). The current directory is the branch's worktree. You run unattended: nobody answers questions, and a script (not you) pushes the branch.

1. The line after this skill names this branch and what to rebase it onto. Run `git rebase` onto that, and resolve every conflict keeping the intent of both sides (tonight's shared decisions are in `.night-flow/notes.md`, if there is one). If `.night-flow/review-findings.md` exists, it holds the ticket review's findings, for context: the branch already passed a second review of them.
2. Then run the fast checks, and finish the rebase. Do not push.

If you cannot resolve it cleanly, run `git rebase --abort` and return status `blocked` with why.
