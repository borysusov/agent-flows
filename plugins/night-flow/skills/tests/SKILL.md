---
name: tests
description: Write failing acceptance tests for one GitHub issue, before any code exists. Used by night-flow's loop for each ticket; also runnable by hand as /night-flow:tests <number>.
disable-model-invocation: true
---

Write the acceptance tests for GitHub issue #$ARGUMENTS of the repo in the current directory, working only in the current directory (a worktree of that repo; this skill's own folder is not the project). You are one run in an unattended night: nobody will answer questions, and a script (not you) pushes. After you, another agent writes the code, and it is not allowed to change your tests.

1. Read the ticket from `.night-flow/ticket.md`, the spec it belongs to from `.night-flow/spec.md` (if there is one) and tonight's other tickets from `.night-flow/tonight.md` (run by hand with no such files: `gh issue view $ARGUMENTS --comments` and its parent issue). State its title. Write tests only for your own ticket's acceptance criteria; the spec and the other tickets tell you which interfaces they share. Your tests expect what `.night-flow/notes.md` decides, if there is one (shared errors, what a missing record returns). The worktree is set up: night-flow already ran the config's `setup` (for example `npm ci`), if it has one. Learn how the project tests: test config, existing tests, any end-to-end setup.
2. Write one test per acceptance criterion a test can check. A criterion the ticket marks by hand (its text says "by hand" or "manual") gets no test: the owner checks it. Each test checks the behaviour from the outside, through the interface the ticket names (exported function, CLI, HTTP API, UI through the project's e2e tool), as a user of that interface sees it. Where the project has end-to-end or integration tests for that area, write it at that level.
   - A variant of the same rule or a matrix of boundary values gets its own test only when the ticket lists it.
   - Run the project's own modules for real, and mock only what lives outside the project (network, clock, third-party services). Never mock a project module.
   - Comments describe only this ticket's behaviour: other tickets change during the night.
3. Run the suite. Your new tests must fail because the behaviour is missing (a failed assertion, or the named function or route doesn't exist yet), not because the test itself is broken. All existing tests must still pass, except those `.night-flow/already-failing.md` (if it exists) lists as already failing on the default branch before tonight: leave those as they are.
4. Commit only test files, message `test: acceptance tests for #$ARGUMENTS`.

Temporary files and copies go inside `$TMPDIR` (the script deletes it when the ticket ends); run each cleanup step as a command of its own, never chained to `git commit`.

Never:
- write or change code that isn't a test;
- change, skip or delete an existing test;
- push, open a PR, or change branches.

Stop early, without guessing, and report it:
- `no-tests`: every acceptance criterion is marked by hand, so there is nothing for a test to check. Commit nothing; the implementer builds the ticket without tests. The script accepts it only when the ticket marks each criterion so, and stops the ticket otherwise.
- `blocked`: a criterion that isn't marked by hand can't be tested as written, or the ticket doesn't say which interface to test it through. Say exactly what's missing.
- `question`: the answer to a question would change the tests. Ask it in one or two sentences.

Finish with status `done` and one line: which criterion each test covers.

**Follow-ups.** Worth doing but outside this ticket (a bug in code the ticket doesn't touch, a missing test elsewhere, a cleanup)? Don't do it: put it in `followUps`, each with `title` (a short issue title) and `why` (one line). The morning review offers to file each one.
