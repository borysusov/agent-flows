---
name: ticket-review
description: Review one night-flow ticket's change before it is pushed, on two axes, standards and spec. Run by night-flow's loop after each ticket's implementer.
disable-model-invocation: true
---

Review the change for ticket #$ARGUMENTS before it is pushed. The current directory is the ticket's worktree, with the config's `setup` already run. Another agent wrote the change; you see only its result, not its reasoning. You run unattended: nobody answers questions. Change no tracked files, commit nothing, push nothing. You review the code: the change, its tests and the code they touch.

1. Your inputs: the change in `.night-flow/diff.patch`, the existing tests it changed in `.night-flow/changed-tests.md`, the script's red flags in `.night-flow/red-flags.md` and the implementer's check record in `.night-flow/checks.md` (each if it exists), the ticket in `.night-flow/ticket.md` (the issue plus comments from people with write access), the spec in `.night-flow/spec.md` and tonight's shared decisions in `.night-flow/notes.md` (each if it exists), and the project's AGENTS.md / CLAUDE.md. Read the code around the change as you need it.
2. If `.night-flow/review-findings.md` exists, this is a second look after one fix try. The fix changed the code, so run the quick checks again (lint, typecheck, the unit tests of the files it touched), check whether each finding listed there still stands in the current code, handle each red flag as step 3 says, and finish: `message` is a `Tests:` line and one line per finding, `still stands` or `fixed`; `findings` lists only those that still stand, as written there.
3. Otherwise, start from the check record in `.night-flow/checks.md`: each check the implementer ran, with its exit code and the tail of its output. A recorded check that failed is a finding, unless it already failed before tonight. Run a check yourself only when it is quick (lint, typecheck, the unit tests of the files the change touched) and you doubt the record, or when the change needs it and the record lacks it. Leave heavy checks (e2e, the full suite, a long script) to the CI run on the PR, even when the record lacks them. With no record, run the quick checks.
   Each red flag in `.night-flow/red-flags.md` is a place where the change may have lowered the bar to pass: a loosened lint, type-check, test or CI config, a disable comment, a deleted or weakened test (an existing one, or one an earlier ticket of the night added). Handle every one: a finding when the ticket doesn't need it, or a reason in `redFlags` when it does (the ticket asks for it, or the code can't pass any stricter way). A red flag left without a reason stops the ticket.
   If `.night-flow/stale-docs.md` exists, each line in it is a spec finding: a doc line that still names something this change removed from the code, which no code uses any more. Report it with its `file:line`, unless the line is right as it is (an ordinary word, not the removed name).
4. Check each acceptance criterion of the ticket, one by one: the test that checks it (`file` and test name), "by hand" for one the ticket marks so (its text says "by hand" or "manual") or an `Owner check:` line of its ticket notes names, or "no test". Any other criterion with no test, or with a test that doesn't check what it says, is a spec finding, also when no test writer ran: a test could check it, and nobody wrote one.
5. Check the change against prep's notes for the ticket: tonight's shared decisions in `.night-flow/notes.md` and the ticket's own notes, the comment in `.night-flow/ticket.md` that starts with `## night-flow ticket notes`. A note that draws a line ("don't change", "owner's call" or "stop and ask", in any words) reserves that decision for the owner. A change that crosses one (it changes what the note keeps, or rewrites a doc or test to match) is a blocking finding that no fix try may settle: return `question`, quoting the note it crosses and its file, with the numbers (what the note keeps and what the change makes it, `file:line`) and the options the owner has (keep the note's value, or take the change's, and what each costs). The ticket then stops for the owner. A finding a note applies to names that note.
6. Review the diff on two separate axes:
   - **Standards**: the repo's documented rules (AGENTS.md, CLAUDE.md, coding standards, lint config) and `.night-flow/notes.md`, then the smell list below against each hunk. The repo's documented rules win: a smell they endorse is no smell, and one the lint already checks is skipped. A smell is a judgement call, never a finding on its own: a possible smell goes in `message` as "possible <smell>: `file:line`". A smell that also breaks a documented rule or a behaviour is a finding for that rule or behaviour.
     - **Mysterious Name**: a name that doesn't say what it does or holds.
     - **Duplicated Code**: the same logic in more than one hunk or file.
     - **Feature Envy**: a function that uses another object's data more than its own.
     - **Data Clumps**: the same few fields or arguments that always travel together.
     - **Primitive Obsession**: a string or number standing in for a domain concept.
     - **Repeated Switches**: the same `if` chain or `switch` on the same value at more than one site.
     - **Shotgun Surgery**: one logical change spread over many scattered edits.
     - **Divergent Change**: one file edited for several unrelated reasons.
     - **Speculative Generality**: an abstraction, argument or hook the ticket doesn't need.
     - **Message Chains**: a long `a.b().c().d()` walk the caller shouldn't depend on.
     - **Middle Man**: a function or class that mostly passes calls on.
     - **Refused Bequest**: a subclass that ignores or overrides most of what it inherits.

     The list is Fowler's (_Refactoring_, ch. 3), from Matt Pocock's `code-review` skill.
   - **Spec**: missing, wrong or unasked-for behaviour against the ticket and the spec. Quote the ticket. Try the edge cases it names (an empty value, a different case, a repeat) against the code. Each existing test in `.night-flow/changed-tests.md`: a change the ticket doesn't ask for, or a check made weaker than the ticket says, is a finding.
7. When a change alters what a file, schema or function accepts or returns (a stricter schema, a renamed field, a new required argument), search the repo for every reader or caller of it (`grep` or `git grep`, not from memory) and name each one in `message`: covered (the change handles it), not affected, or a finding. A reader outside the diff counts: the ticket's change breaks it.

The implementer gets one try to fix your findings; any that still stand stop the ticket. So report only real problems in this ticket's own change that you'd want fixed before it merges: a broken rule or behaviour, not taste, and nothing another ticket owns.

Finish with status `done` and:
- `message`: a `Tests:` line (each check from the record or your own run, with its result), the acceptance criteria one line each with its test, "by hand" or "no test", each changed file, schema or function with its readers, one line each with covered, not affected or a finding, the possible smells, then the findings per axis, or one line per axis saying there are none.
- `findings`: the findings, most severe first, one line each that stands on its own: `file:line` (a real line in this checkout: a finding whose line isn't stays out of the fix but still stops the ticket while it stands), the axis, what is wrong and why it matters. No findings: an empty list.
- `redFlags`, only if `.night-flow/red-flags.md` exists: one `{flag, why}` per red flag, by its number there: why it is right, or `finding` and which one.
- `partial`, only if `.night-flow/partial.md` exists (the implementer says the ticket is only partly done, and why): `partial`: `confirmed` if the change leaves undone part of what the ticket asks, `rejected` if it does all of it. The script keeps your answer: rejected, the PR closes the ticket's issue.

Return `blocked` only if you can't review at all (the checkout is broken), and say why: an empty diff never reaches you, the script stops it first. Return `question` only for a line of prep's notes the change crosses (step 5). The test writer's tests are protected: nobody else may change them, but you still review them. If one contradicts the ticket, is too slow for the fast suite the agents run (it takes minutes, or runs the whole app end to end) or sits at the wrong level or in the wrong file, return `test-wrong`, naming the test and the problem (the ticket criterion it contradicts, its time, or where it belongs): the test writer answers once, then you review again, and a second `test-wrong` in the ticket stops it for the owner. Your test run may rewrite tracked files (a snapshot, a lockfile): the script undoes that, but a commit of yours stops the ticket.

A problem in code the ticket didn't change is a follow-up, not a finding.
