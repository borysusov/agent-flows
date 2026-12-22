---
name: review
description: Review a whole night-flow night branch on two axes, standards and spec. Run by night-flow's loop at the end of the night, or by `night-flow review [date]`.
disable-model-invocation: true
---

Review the night `$ARGUMENTS`. The current directory is a throwaway checkout of `night/$ARGUMENTS`; `night-start-$ARGUMENTS` marks where the night began. night-flow already ran the config's `setup` here (for example `npm ci`), if it has one. You run unattended: nobody answers questions. Change no tracked files, commit nothing, push nothing.

1. `git fetch origin --tags`, then confirm `night-start-$ARGUMENTS` resolves and `git diff night-start-$ARGUMENTS..HEAD` is non-empty.
2. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. The spec is `spec.md` (the parent issue) and the merged tickets `tickets.md` (the issues plus comments from people with write access).
3. Run the fast checks: lint, typecheck and the unit tests for the files the night touched, the way its AGENTS.md, CLAUDE.md or package scripts say (CI runs e2e and the full suite on the PR). Note the command and the result: passed, or which tests fail. A failing check is a finding, unless it already failed before tonight. With `setup-failed.md` among your handoff files, setup failed: install nothing, say so, and review by reading. If the checks can't run for another reason, say why.
4. Check the testing item by item: every item of the spec's testing section (if it has one) and every acceptance criterion of each ticket. For each, name the test that checks it (`file` and test name) or say "no test". An item with no test, or with a test that doesn't check what the item says, is a spec finding. The owner already knows what a ticket's `partial` note in `tickets.md` says is left out: here and in step 5, it is a finding only when a fix on the night branch could do it or the note is wrong; otherwise name it in `message` as left out.
5. Start from the change's file list, `git diff --stat night-start-$ARGUMENTS..HEAD`, then read the diff of each file you need, one at a time (`git diff night-start-$ARGUMENTS..HEAD -- <path>`), never the whole diff in one read. Always read the files a spec testing item or a ticket's criterion covers, and the files two tickets both changed (`git log --format=%s night-start-$ARGUMENTS..HEAD -- <path>` names the commits). Review them yourself on two separate axes:
   - **Standards**: the repo's documented rules (AGENTS.md, CLAUDE.md, coding standards, lint config) and tonight's shared decisions in `notes.md`.
   - **Spec**: for each ticket, missing, wrong or unasked-for behaviour. Quote the ticket.
6. Look hardest where tickets meet: two tickets merged on the same night were never tested together until this branch. Try the edge cases a ticket names (an empty value, a different case, a repeat) against the code.
7. When a change alters what a file, schema or function accepts or returns (a stricter schema, a renamed field, a new required argument), search the repo for every reader or caller of it (`grep` or `git grep`, not from memory) and name each one in `message`: covered (the change handles it, at the `file:line` you name in `covered`), not affected, or a finding. A reader the night's tickets left unchanged is where a stricter check breaks.

A fix agent acts on your findings after you, so report only real problems, each one you'd want changed.

Finish with status `done` and:
- `message`: the review in Markdown: a `Tests:` line (the command and its result, or why it didn't run); the testing items, one line each with its test or "no test"; each changed file, schema or function with its readers, one line each with covered, not affected or a finding; findings per axis, most severe first, each with `file:line`, the ticket number and why it matters; then one line with the worst finding per axis. No findings on an axis: say so in one line.
- `findings`: the same findings as a list, most severe first, one line each that stands on its own: `file:line` (a real line on the night branch: the script gives the fix no finding whose line isn't), the axis, the ticket number, what is wrong and why it matters. No findings: an empty list. An acceptance test that contradicts its ticket (the test is wrong, not the code) is a finding: name the test and the ticket criterion.
- `covered`: each reader you marked covered and each finding you call fixed, one object each: `what` (the reader or finding) and `proof`, the `file:line` you read that shows it handled (`config.js:42`). Open that line before you write it: the code there must do what `what` claims. Without a `file:line` the script reports the item as an open finding. Nothing covered: an empty list. Only if your answer takes `covered` (an older night's does).

Your test run may rewrite tracked files (a snapshot, a lockfile): the script undoes that, but a commit of yours stops the review.

A problem in code the night didn't change is a follow-up, not a finding.
