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

**Lane**:
A group of tickets that run one after another, never at the same time. A ticket with no `lane:*` label is in a lane of its own.
_Avoid_: track, chain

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
A choice the code agent made that its ticket and spec didn't settle, in its answer's `decisions`. The night PR lists each one, for the owner to check.
_Avoid_: assumption

**Night folder**:
A night's own folder under ~/.night-flow/<owner>-<repo>/, named by its id: its records (results.json, snapshot.json, review.md, fix.json), night.log, each agent run's file, its worktrees and temp folders, and the report. Past nights' folders still read.
_Avoid_: state folder, night dir

**Night files**:
A night read back whole from its night folder, as the report reads it: its records, queue snapshot, agent runs, night.log, review and fix. "Tonight" stays the word for tonight's queue (tonight.md), not for these.
_Avoid_: night state, night data

## Steps

**Step**:
One agent's job, with one answer, such as writing a ticket's tests or reviewing it. In code, a module in `steps/` with its `Step` record (STEP), its brief and its verify.
_Avoid_: role, stage, phase, agent (when meaning the step)

**Brief**:
What a step's agent is given: its instructions and the files it reads.
_Avoid_: prompt (when meaning all of it), task

**Answer**:
What a step's agent returns, in a fixed shape the script reads.
_Avoid_: result, output, response

**Verify**:
The script's own check of the facts after a step; it trusts no claim in the answer it can check itself.
_Avoid_: validate, review (a review is a step)

**Tidy**:
What the script puts back in the worktree right after a step's agent, before any check, such as a rebase the agent left unfinished. It decides nothing.
_Avoid_: cleanup (that is the end of the night's chores)

**Agent run**:
One `claude -p` for a step's agent, from its command line to its answer: the usage-limit waits, the one retry, the budget and credit checks, and its run file. A launch starts the process and returns what it printed and its exit code; the tests' fake launch scripts the agents' answers instead.
_Avoid_: claude call, agent call, Runner

**Protected lines**:
The lines the test writer's commits added to a ticket's tests, which no other agent may change: after every step the script checks they are still there, unchanged, and stops the ticket if not. The one change allowed is a test's own timeout added or raised, with the rest of the test unchanged (`git/timeouts.py`, #506). In code, `git/protected_lines.py`; its stop and gap say "protected lines" (the stop kind's key stays `test-guard`, so old nights still read).
_Avoid_: guarded tests, locked tests

**Seam**:
A module or export a test imports to reach the logic it checks. When a criterion's logic has none yet (it sits inside a plain script), the test writer tests a new one it names in its answer's `seams` (path, export, why), and the implementer creates it by moving the logic there, so the original caller imports it; it gets them in `seams.md`.
_Avoid_: entry point

**Existing test**:
A test line that was there when the night started, at its night start tag. A fix step that changes or deletes one stops its ticket; a test the ticket, the night or an earlier ticket of the night added is not one, and a change to an earlier ticket's still shows to the ticket review as a red flag.
_Avoid_: old test, original test

**Check record**:
The checks the implementer ran, in its answer: each command, its exit code and the tail of its output. The script keeps it with the ticket, and the ticket review starts from it instead of running those checks again.
_Avoid_: check log

**Red flag**:
A place in a ticket's diff where the change may have lowered the bar to pass: a changed lint, type-check, test or CI config, a new disable comment, a deleted or weakened test (an existing one, or one an earlier ticket of the night added). The script finds them by a rule; the ticket review makes each a finding or says why it is right, and one left without a reason stops the ticket. In code, `git/red_flags.py`.
_Avoid_: smell (a smell is the review's judgement call)

**Agent's name**:
What the live board, night.log and the report call a step's agent: by what it does, always ending in "agent": test agent (the test writer), code agent (the implementer), ticket review agent, review fix agent, CI fix agent, rebase agent, night review agent, night fix agent. In code, `step_name()`, from the step's run name; the run names stay (`tests`, `build`), in run files (`3-build-221437.json`) and night.log's timing lines, so old nights still read. A running agent's row also shows its **current command**: the last Bash command it started, which night-flow's `now.py` hook keeps for the board.
_Avoid_: build (it reads as compiling), tests (as a step's name on the board)

**Handoff**:
The files passed between the script and a step's agent: the brief going in and the answer coming back.
_Avoid_: context, payload

## What a night finds

**Stop**:
The end of a ticket, or of the whole night, before it is done, with a reason the owner reads.
_Avoid_: failure, abort, block

**GitHub down**:
A while GitHub or the network doesn't answer a `gh` call (a 5xx, "Something went wrong", a timeout, a secondary rate limit). Each call waits it out with growing pauses on its own clock, and no new ticket starts meanwhile; after an hour the call's ticket stops with the `github-down` kind. In code, `github/outage.py`.
_Avoid_: GitHub outage stop

**Second try**:
One more go, once the queue ends, for each ticket stopped as GitHub down: from its open PR, from opening its PR, or from the start, each on the queue under the night's cap and lanes. The second tries share one wait for GitHub (`SECOND_TRY_WAIT`). A ticket stopped for its own reasons gets none. In code, `flows/second_try.py`.
_Avoid_: second pass

**Kept work**:
The branch and open PR of a ticket still stopped as GitHub down at the night's end, left on GitHub instead of undone, and recorded as `kept`, also in `kept-work.json` beside the repo's nights, which no night's cleaning removes. The next night picks the ticket up from them; a ticket stopped for its own reasons has none.
_Avoid_: leftover branch

**Gap**:
Something that went wrong in night-flow itself during a night, as opposed to in the code it built.
_Avoid_: bug, incident

**Kind**:
The category a stop or gap is filed under, set where it happens rather than guessed from its words. In code, a `StopKind`.
_Avoid_: type, category

**Follow-up**:
Something an agent noticed outside its ticket, kept for the owner to file as a new issue.
_Avoid_: todo, finding, side issue
