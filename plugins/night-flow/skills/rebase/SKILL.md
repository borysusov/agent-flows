---
name: rebase
description: Resolve the conflicts of one night-flow branch's rebase onto the night branch. Run by night-flow's loop when a branch's rebase conflicts.
disable-model-invocation: true
---

Rebase the branch for `$ARGUMENTS` (a ticket number, or `night` for the fix of the night review's findings). The current directory is the branch's worktree. You run unattended: nobody answers questions, and a script (not you) pushes the branch.

1. night-flow already started the rebase: the line after this skill names this branch, what it is being rebased onto, and the files it stopped on. Resolve those conflicts keeping the intent of both sides, `git add` them and `git rebase --continue`; resolve any later stop the same way (tonight's shared decisions are in `notes.md`). Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. `.night-flow/review-findings.md` holds the ticket review's findings, for context: the branch already passed a second review of them.
2. Then run the fast checks, and finish the rebase. Do not push.

If you cannot resolve it cleanly, run `git rebase --abort` and return status `blocked` with why.

With `owner-notes.md` among your handoff files, answer that whole list in `notes` as it stands after your work, one line each: keep what still holds, merge what says the same, drop what is moot.
