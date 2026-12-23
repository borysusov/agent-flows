---
name: ticket
description: Build one GitHub issue end to end in the current worktree, test-first, and commit. Used by night-flow's loop for each ticket; also runnable by hand as /night-flow:ticket <number>.
disable-model-invocation: true
---

Build GitHub issue #$ARGUMENTS of the repo in the current directory, working only in the current directory (a worktree of that repo; this skill's own folder is not the project). You are one run in an unattended night: nobody will answer questions, and a script (not you) pushes, opens the PR and merges.

1. Your handoff files are in `.night-flow/`: read only those your prompt's `Your handoff files` line names. Each one is optional: a file that isn't there is not for this run. The ticket is `ticket.md`: the issue and the comments from people with write access; the spec it belongs to is `spec.md`, and tonight's other tickets are `tonight.md`: other agents build those tonight. Run by hand with no handoff files: `gh issue view $ARGUMENTS --comments` and its parent issue. State its title. When your prompt's handoff line lists no `spec.md` but `ticket.md` names a spec (a `## Parent #N` line), this repo has no issue #N: answer `blocked`, naming it. The worktree is set up: night-flow already ran the config's `setup` (for example `npm ci`), if it has one.
   - Build only your own ticket, but as part of the whole: follow the spec's implementation decisions, reuse shared code that already exists, and put logic other tickets will need where the spec says, not inside your feature. Don't build what another ticket tonight owns.
   - Follow `notes.md`: prep's decisions that tonight's tickets share.
   - Nothing built earlier tonight has shipped: change tonight's code and file formats in place, with no migration and no support for an in-between format.
2. Another agent already committed failing acceptance tests for this ticket (`git log`: `test: acceptance tests for #$ARGUMENTS`). Your job is to make them pass.
   - No line of a test is frozen: those tests and the ones from before tonight are under the review gate. Change one only when the ticket can't pass otherwise and the test stays as strict (say, a timeout raised for a test that really starts a server), in a commit of its own whose message says why; the ticket review accepts or refuses each such change. A test that contradicts the ticket is one you fix this way, its commit message naming the ticket criterion it contradicted; answer `question` only when the ticket leaves open which one is right. Never change `.github/workflows/`: that stops the ticket for the owner.
   - A criterion the ticket marks by hand (its text says "by hand" or "manual"), or that an `Owner check:` line of its ticket notes names, is the owner's to check in the morning: it gets no test, and you don't stop on it. List each in `pr.md` under "Check by hand", with what to do.
3. Make the acceptance tests pass one at a time, red → green: run one and see it fail (red), write the least code that makes it pass (green), then take the next. Call the Skill `mattpocock-skills:tdd` if your skills list has it (the repo's own settings enable that plugin) and follow it, with one change: the acceptance tests are the agreed seams, written before you started, and the loop runs over them one at a time, so confirm them, and any test you add below, with nobody. Without it, the loop above is the method: each test a tracer bullet that the next one learns from, code written only for the test in front of you. Add a test only where an acceptance criterion has none.
   - A change that removes something also updates every doc and test that names it, and adds a test that it's gone (say, the removed option is rejected) where one can check that.
   - A bug that won't reproduce is still traced in the code: read the code paths that can fail and fix the likeliest cause, or say in `pr.md` why none was found. Any logging you add goes alongside that.
4. Run the fast checks: the ticket's acceptance tests that are unit tests, the fast tests near the code you changed, and typecheck and lint if the project has them; CI runs e2e and the full suite on the PR. Also run each check the acceptance criteria, an `Allowed check:` line in the ticket, or the repo's own rules (`AGENTS.md`, `CLAUDE.md`, its PR template) name that CI can't run (an end-to-end run on the owner's real data, a performance or bundle-size comparison). A comparison runs against the night branch this branch started from (`origin/night/<date>`, in `git branch -r`). Done when every check passes.
   - A server a named check needs (a run on the owner's real data) is stopped when that check ends.
   - A check fails, or a comparison is worse than the repo's own threshold: find the cause, fix it, run the check again. Up to `maxFixTries` fixes per check (2 unless `night-flow config` shows another value).
   - Still failing after those: stop with `question`, giving the check, its last result and what you tried.
   - A check that can't run here (missing hardware, data, a tool): stop with `blocked` and say what's missing. A criterion marked by hand is not such a check (step 2).
5. Commit to the current branch, message ending with `(#$ARGUMENTS)`. Small commits are fine.
6. Write the PR body to `.night-flow/pr.md` (git-ignored; the script publishes it and adds the `Closes` (or `Part of`) and attribution lines):
   - the repo's own PR rules shape it: its PR template in `.github/`, `AGENTS.md`, `CLAUDE.md`. With none: a short summary of what changed, and the test that covers each acceptance criterion;
   - each check from step 4, its command and its result (a comparison's numbers);
   - images those rules ask for (screenshots, charts) in `.night-flow/evidence/`; don't link them in `pr.md`. They stay on this machine.

   Done when `pr.md` covers every section the rules ask for and every check.

Never:
- push, open or merge a PR, or change branches;
- delete, skip or weaken an existing test to make the ticket pass, unless the ticket asks for exactly that change;
- build what other tickets ask for, or edit issues, labels or other tickets.

Stop early, without guessing, and report it:
- `blocked`: the ticket is impossible, contradicts itself or an existing test, has no acceptance criteria, or needs something you don't have. Say exactly why.
- `question`: the answer to a question would change the code. Ask it in one or two sentences.

Finish with status `done` and a one-line summary of what you built, in the repo's own words: it and your notes name no `.night-flow` file (the owner reads them in the night PR and can't open those). Give `checks` on every answer, the check record the ticket review reads instead of running your checks again: one `{command, exit, tail}` per check you ran in step 4, its exit code and the last lines of its output (an empty list if you ran none). When your change does only part of what the ticket asks, by the ticket's own words and not its tests', whatever the reason (the spec leaves the rest for later, a criterion can't hold in full), also give a `partial` note: one line with what is asked and what is left out. The script then writes `Part of` instead of `Closes`, and the issue stays open for the rest. When you made a choice the ticket and its spec didn't settle (a name, a default, an edge case's behaviour, a library), give a `decision` note for each: one line, the choice and why. The owner reads them in the night PR.

With `owner-notes.md` among your handoff files, answer that whole list in `notes` as it stands after your work, one line each: keep what still holds, merge what says the same, drop what is moot.
