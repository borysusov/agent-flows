# night-flow glossary

The words night-flow's code, prompts, issues and reviews use. One word per idea: when two words could name the same thing, use the one here, not the ones under _Avoid_.

## The night

**Night**:
One run of night-flow over a queue of tickets on one repo, from its start to its end report.
_Avoid_: run, session, batch

**Night branch**:
The branch a night merges its tickets into, so the default branch stays untouched until the owner merges it.
_Avoid_: base branch, target branch

**Ticket**:
One GitHub issue in the night's queue, built as one pull request into the night branch. In code, a `Ticket` is also what a step runs on: the ticket's number, worktree, branch, PR and start (the night start tag: what its steps count as existing tests). The night's steps (its review and its fix) run on one whose number is "night".
_Avoid_: task, job, ticket record, context, target

**Flow**:
The order of steps a night takes, for each ticket and then for the night as a whole, with every decision between them.
_Avoid_: pipeline, workflow

**CI wait**:
What takes a ticket's PR from open to merged, or to the reason it can't be: it looks at the PR's checks each poll, re-runs a failed Actions check once its run has finished, and merges once they pass. Its answer is merged, conflict, red or a stop.
_Avoid_: shipping, Shipper

**Ticket branch**:
A ticket's own branch (or the night fix's, or a CI fix's for the night PR: `review-fix/`), and what the script does to it outside an agent run: rebase it onto the night branch, push it, open its PR, read its failed checks' logs, and remove it, on GitHub too, with its worktree once the CI wait merged it. The flow takes a branch to merged through these and the CI wait.
_Avoid_: ship, Shipper

**Night PR**:
The one PR from the night branch into the default branch. The night opens it as a draft once its review's fix merged into the night branch (or finds the one an earlier start opened), waits for its CI with a CI fix on red through its own PR into the night branch, and writes its description when the night ends: the summary, each ticket's before → after, the decisions made without the owner, the risks, the owner's checklist and the follow-ups. `/night-flow:morning` marks it ready; night-flow never merges it.
_Avoid_: release PR, merge PR

**Decision**:
A choice the code agent made that its ticket and spec didn't settle, in its answer's notes. The night PR lists each one, for the owner to check.
_Avoid_: assumption

**Owner's notes**:
A ticket's one current list of decisions, checks by hand and partial notes for the owner. Each agent reads the list so far (`owner-notes.md`) and answers with the whole list after its work; the report shows the last one. Follow-ups are not in it: they add up across agents.
_Avoid_: remarks, todo list

**Night folder**:
A night's own folder under ~/.night-flow/<owner>-<repo>/, named by its id: its logs (each event, each agent run's file), its worktrees and temp folders, and the report. GitHub, not this folder, holds a ticket's progress.
_Avoid_: state folder, night dir

**Night files**:
A night read back whole from its night folder, as the report reads it: its events, agent runs and report. "Tonight" stays the word for tonight's queue (tonight.md), not for these.
_Avoid_: night state, night data

## Steps

**Step**:
One agent's job, with one answer, such as writing a ticket's tests or reviewing it. In code, a module in `steps/` with its `Step` record (STEP), its brief and its verify.
_Avoid_: role, stage, phase, agent (when meaning the step)

**Brief**:
What a step's agent is given: its instructions and the files it reads.
_Avoid_: prompt (when meaning all of it), task

**Answer**:
What a step's agent returns, in a fixed shape the script reads: `done`, `question` or `blocked`, its own words, and optional notes for the owner.
_Avoid_: result, output, response

**Verify**:
The script's own check of the facts after a step, such as a commit made or the worktree clean; it trusts no claim in the answer it can check itself, and judges no meaning.
_Avoid_: validate, review (a review is a step)

**Agent run**:
One `claude -p` for a step's agent, from its command line to its answer, under the one failure rule and the night's budget, with its run file.
_Avoid_: claude call, agent call, Runner

**Seam**:
A module or export a test imports to reach the logic it checks. When a criterion's logic has none yet (it sits inside a plain script), the test writer tests a new one it names in its answer's `seams` (path, export, why), and the implementer creates it by moving the logic there, so the original caller imports it; it gets them in `seams.md`.
_Avoid_: entry point

**Existing test**:
A test that was there when the night started, at its night start tag. A later agent may change one with a reason, and the ticket review must accept it; the fact list names each changed test file.
_Avoid_: old test, original test

**Check record**:
The checks the implementer ran, in its answer: each command, its exit code and the tail of its output. The script keeps it with the ticket, and the ticket review starts from it instead of running those checks again.
_Avoid_: check log

**Fact list**:
What the script tells a review about a branch, from git alone: which files the test writer committed, which test files that existed before the night changed, and which check-config files changed. The review judges whether each change is acceptable.
_Avoid_: fact sheet, evidence list

**Delta review**:
A short review of only the agent commits made after a branch's last approving review, such as a CI fix, a rebase agent's commit or a night fix. No agent commit merges without one.
_Avoid_: partial review, re-review

**Agent's name**:
What night.log and the report call a step's agent: by what it does, always ending in "agent": test agent (the test writer), code agent (the implementer), ticket review agent, review fix agent, CI fix agent, rebase agent, night review agent, night fix agent.
_Avoid_: build (it reads as compiling), tests (as a step's name)

**Handoff**:
The files passed between the script and a step's agent: the brief going in and the answer coming back.
_Avoid_: context, payload

## What a night finds

**Stop**:
The end of a ticket, or of the whole night, before it is done. A stopped ticket keeps its branch and its PR, as a draft, for a later night to restart.
_Avoid_: failure, abort, block

**Stop words**:
What a stop says: the agent's own words when it answers `question` or `blocked`, or the failing call's own words (git's, GitHub's or claude's). The report quotes them; nothing sorts them into kinds.
_Avoid_: stop message, stop text

**The one failure rule**:
How every outside call (gh, git, claude) fails: retried with growing pauses for about an hour, then it stops only its own ticket. One that waiting can't fix stops it at once; a stalled agent runs once more. The same words stopping two tickets in a row stop the night.
_Avoid_: retry policy, backoff rule

**Gap**:
Something that went wrong in night-flow itself during a night, as opposed to in the code it built.
_Avoid_: bug, incident

**Follow-up**:
Something an agent noticed outside its ticket, kept for the owner to file as a new issue.
_Avoid_: todo, finding, side issue
