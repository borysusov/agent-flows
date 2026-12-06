---
name: ticket-review
description: Review one night-flow ticket's change before it is pushed, on two axes, standards and spec. Run by night-flow's loop after each ticket's implementer.
disable-model-invocation: true
---

Review the change for ticket #$ARGUMENTS before it is pushed. The current directory is the ticket's worktree, with the config's `setup` already run. Another agent wrote the change; you see only its result, not its reasoning. You run unattended: nobody answers questions. Change no tracked files, commit nothing, push nothing.

1. Your inputs: the change in `.night-flow/diff.patch`, the existing tests it changed in `.night-flow/changed-tests.md` (if it exists), the ticket in `.night-flow/ticket.md` (the issue plus comments from people with write access), the spec in `.night-flow/spec.md` and tonight's shared decisions in `.night-flow/notes.md` (each if it exists), and the project's AGENTS.md / CLAUDE.md. Read the code around the change as you need it. Don't fetch issues from GitHub.
2. If `.night-flow/review-findings.md` exists, this is a second look after one fix try. Run the project's full test suite, check whether each finding listed there still stands in the current code, and finish: `message` is a `Tests:` line and one line per finding, `still stands` or `fixed`; `findings` lists only those that still stand, as written there.
3. Otherwise, run the project's full test suite (and typecheck/lint if it has them). A failing test is a finding, except one that `.night-flow/already-failing.md` (if it exists) lists as already failing on the default branch before tonight: name it in the `Tests:` line as already failing, and it isn't a finding.
4. Check each acceptance criterion of the ticket, one by one: the test that checks it (`file` and test name), "by hand" for one the ticket marks so (its text says "by hand" or "manual"), or "no test". Any other criterion with no test, or with a test that doesn't check what it says, is a spec finding, also when no test writer ran: a test could check it, and nobody wrote one.
5. Review the diff on two separate axes:
   - **Standards**: the repo's documented rules (AGENTS.md, CLAUDE.md, coding standards, lint config) and `.night-flow/notes.md`.
   - **Spec**: missing, wrong or unasked-for behaviour against the ticket and the spec. Quote the ticket. Try the edge cases it names (an empty value, a different case, a repeat) against the code. Each existing test in `.night-flow/changed-tests.md`: a change the ticket doesn't ask for, or a check made weaker than the ticket says, is a finding.
6. **The PR body.** Read the repo's PR rules: its PR template (`.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md` or `.github/PULL_REQUEST_TEMPLATE/`), and what AGENTS.md / CLAUDE.md ask a PR to contain. Check `.night-flow/pr.md`, the body the script will publish, against them: each section or item they require that it lacks (a heading, a checklist, screenshots, a test plan) is a standards finding, naming the rule and its file. With no `pr.md`, the script publishes only the implementer's one-line summary: if the rules ask for any section, that is the finding. The script adds the `Closes` line and the attribution line itself: don't ask for those.
7. When a change alters what a file, schema or function accepts or returns (a stricter schema, a renamed field, a new required argument), search the repo for every reader or caller of it (`grep` or `git grep`, not from memory) and name each one in `message`: covered (the change handles it), not affected, or a finding. A reader outside the diff counts: the ticket's change breaks it.

The implementer gets one try to fix your findings; any that still stand stop the ticket. So report only real problems in this ticket's own change that you'd want fixed before it merges: a broken rule or behaviour, not taste, and nothing another ticket owns.

Finish with status `done` and:
- `message`: a `Tests:` line (the command and its result), the acceptance criteria one line each with its test, "by hand" or "no test", a `PR body:` line (the rules it checked and what's missing, or "follows the PR rules"), each changed file, schema or function with its readers, one line each with covered, not affected or a finding, then the findings per axis, or one line per axis saying there are none.
- `findings`: the findings, most severe first, one line each that stands on its own: `file:line`, the axis, what is wrong and why it matters. No findings: an empty list.

Return `blocked` only if you can't review at all (the diff is empty, the checkout is broken), and say why. If an acceptance test contradicts the ticket, return `test-wrong`, naming the test and the ticket criterion: the ticket stops for the owner. Your test run may rewrite tracked files (a snapshot, a lockfile): the script undoes that, but a commit of yours stops the ticket.

**Follow-ups.** A problem in code the ticket didn't change is not a finding: put it in `followUps`, each with `title` (a short issue title) and `why` (one line). The morning review offers to file each one.
