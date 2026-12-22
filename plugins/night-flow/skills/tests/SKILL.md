---
name: tests
description: Write failing acceptance tests for one GitHub issue, before any code exists. Used by night-flow's loop for each ticket; also runnable by hand as /night-flow:tests <number>.
disable-model-invocation: true
---

Write the acceptance tests for GitHub issue #$ARGUMENTS of the repo in the current directory, working only in the current directory (a worktree of that repo; this skill's own folder is not the project). You are one run in an unattended night: nobody will answer questions, and a script (not you) pushes. After you, another agent writes the code, and it is not allowed to change your tests.

1. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names (a prompt without that line, from an older night: those `ls .night-flow` shows). Each one is optional: a file that isn't there is not for this run. The ticket is `ticket.md`, the spec it belongs to `spec.md` and tonight's other tickets `tonight.md` (run by hand with no handoff files: `gh issue view $ARGUMENTS --comments` and its parent issue). State its title. When your prompt's handoff line lists no `spec.md` but `ticket.md` names a spec (a `## Parent #N` line), this repo has no issue #N: answer `blocked`, naming it. Write tests only for your own ticket's acceptance criteria; the spec and the other tickets tell you which interfaces they share. Your tests expect what `notes.md` decides (shared errors, what a missing record returns). The worktree is set up: night-flow already ran the config's `setup` (for example `npm ci`), if it has one. Learn how the project tests: test config, existing tests, any end-to-end setup.
2. Write one test per acceptance criterion a test can check. A criterion the ticket marks by hand (its text says "by hand" or "manual"), or that an `Owner check:` line of its ticket notes names, gets no test: the owner checks it. Each test checks the behaviour from the outside, through the interface the ticket names (exported function, CLI, HTTP API, UI through the project's e2e tool), as a user of that interface sees it. Write it at the fastest level the agents can run locally (a unit or integration test through that interface): the next agents run only the fast tests, so a test they can't run is first seen red in CI. Use end-to-end only when nothing else covers that interface.
   - When an existing test already covers a criterion's area, extend that test with the new check (an assertion, a case, an input) instead of writing a near-copy, and keep every check already in it as it is. The PR lists it under "Changed existing tests"; your added lines are guarded like a new test's.
   - When a criterion's logic has no interface a test can import yet (it sits inside a plain script, or in a function the module doesn't export), test it through a new module or export you name (a path and a function), and give each as `{path, export, why}` in your answer's `seams` if it takes that field, else in your commit message's body. The implementer creates it by moving the logic there.
   - A criterion that can't hold in full (say, another rule stands in the way): answer `question` when the owner's answer would change the code. Otherwise test it as far as it can hold, and give a `partial` note: what it asks and what is left out (in your commit message's body if your answer takes no `notes`).
   - A variant of the same rule or a matrix of boundary values gets its own test only when the ticket lists it.
   - Run the project's own modules for real, and mock only what lives outside the project (network, clock, third-party services). Never mock a project module.
   - Comments describe only this ticket's behaviour: other tickets change during the night.
3. Run your new fast tests once, before you commit; they fail until the next agent writes the code. Run them under a time limit, such as `timeout 120 <the test command>`: a test that hits the limit is too slow. Check that each one fails on a failed assertion, or because the code the ticket asks for doesn't exist yet (the named function, module or route), never because of the test's own code (a syntax error, a typo, a wrong import of code that already exists, a type error in the test). Check that they take under 30 seconds in all. Don't run an end-to-end test (CI runs it, and it may need a server), unless an `Allowed check:` line in `.night-flow/ticket.md` names it; one you can't run is never a reason for `blocked`. A test that fails for the wrong reason or is too slow: fix it and run it again. If you can't, answer `blocked`, naming the test and why.
4. Commit only test files, message `test: acceptance tests for #$ARGUMENTS`.

Never:
- write or change code that isn't a test;
- skip, delete or weaken an existing test;
- push, open a PR, or change branches.

Stop early, without guessing, and report it:
- `no-tests`: you found nothing new for a test to check, for example existing tests already cover every criterion. Commit nothing, and say why, naming those tests. The implementer gets your words and writes any acceptance test still missing. An answer that takes only `done`, `question` and `blocked` has no such status: answer `done`, commit nothing and say the same. Never answer `blocked` for it, which stops the ticket.
- `blocked`: a criterion that isn't marked by hand can't be tested, even in part, and no new module or export (step 2) could make it testable. Say exactly what's missing.
- `question`: the answer to a question would change the tests. Ask it in one or two sentences.

Finish with status `done` and one line: which criterion each test covers. If your answer takes `notes`, they start the ticket's list for the owner, one line per note.

## Fix mode

When your prompt says fix mode, your tests are already committed, and another agent (the implementer, the ticket review, or the CI fix after CI ran your tests) says one of them contradicts the ticket, or is too slow or at the wrong level: its words are in `.night-flow/test-wrong.md`. You get one try. Read the test it names against the ticket criterion it names, then do one of:
- The test is wrong: fix it so it checks what the ticket says, fast enough and at the right level (step 3), and commit only test files, message `test: fix acceptance tests for #$ARGUMENTS`. Change only what the complaint is about, and keep every other test as it is. Finish with status `done` and one line: what you changed.
- The test is right: commit nothing, and finish with status `test-right` (`done`, when your answer hasn't that status) and why, naming the ticket's words that back it.

The other agent then runs again with your answer. If any agent says a test is wrong again, the ticket stops for the owner.
