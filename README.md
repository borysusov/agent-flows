# night-flow

Give Claude your GitHub issues in the evening. In the morning, you get one branch of tested, reviewed work to check.

night-flow keeps the AI on a short leash. A deterministic script does everything it can, Claude only gets small single jobs, and the script checks each answer.

It's a Claude Code plugin plus a small Python command, for people who already use Claude Code on a GitHub repo with CI.

## The idea: a script runs the night, Claude only writes

Most of a night is bookkeeping: pick the next ticket, make a branch, open a PR, wait for CI, merge. None of that needs an AI, and none of it should be left to one. So night-flow splits the work in two:

| A plain script does | Claude does |
|---|---|
| picks which ticket goes next | writes failing tests for the ticket |
| makes the branch and a separate folder for it | writes the code until those tests pass |
| checks the code didn't change the tests | reviews the ticket, and fixes what the review found |
| pushes and opens the PR | fixes CI when it's red |
| waits for CI, re-runs a red check once | fixes a merge conflict |
| merges once CI is green | reviews the whole night, and fixes what it found |
| stops a ticket and writes down why | |
| writes the morning report | |

The script is deterministic: the same input gives the same result, every time. Claude never decides what runs next, whether a test counts, or when something merges. Each Claude step is a fresh `claude -p` run that only sees its own job.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/night-dark.svg">
  <img alt="One night: you and Claude pick tickets in the evening, then the script opens the night, runs a queue of tickets in parallel, the night review and fix, cleanup and report, and you merge in the morning. Grey is deterministic script, coral is Claude." src="docs/images/night.svg" width="680">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/ticket-dark.svg">
  <img alt="One ticket: the script sets it up, Claude writes tests and code, the script checks them, Claude reviews, the script pushes, waits for CI and merges. A red CI goes to a Claude CI fix, a conflict to a Claude rebase, and both go back to the push." src="docs/images/ticket.svg" width="680">
</picture>

## An example

Say your repo has three open issues: "Add CSV export", "Fix the date format on invoices" and "Show a spinner while saving".

1. **Evening.** In Claude, run `/night-flow:prep`. It reads the issues, asks about anything unclear ("which date format?") and labels the three for tonight.
2. **Before bed.** In a terminal, run `night-flow start`. Leave the laptop open and plugged in.
3. **Overnight.** Each ticket gets its own branch. Claude writes the tests first, then the code. The script checks that the tests weren't changed, opens a PR into the night branch `night/2026-12-08`, waits for CI and merges.
4. **Morning.** Run `/night-flow:morning`. You get a report of what happened and one draft PR of the night's work into `main`, its CI already green and its description listing the decisions, risks and your checks by hand. You review it, the morning marks it ready, and you merge it yourself. If the spinner ticket had an open question, it stopped with the question on its issue, and the other two still got merged.

## What you need

- Python 3.9 or later (no packages).
- `gh` 2.94 or later and `claude`, both signed in.
- A GitHub Actions workflow that runs on pull requests into `night/**`. A night merges only what CI checked ([details](plugins/night-flow/README.md#how-a-pr-merges)).
- A machine that stays awake all night. On a Mac: lid open, charger in.
- A budget. Each Claude run is capped at `maxBudgetUsd` ($5 by default), but nothing caps a whole night: ten tickets take 30 or more runs. `night-flow cost` shows what your past nights cost.

## Install

    claude plugin marketplace add borysusov/agent-flows
    claude plugin install night-flow@agent-flows

## Use

In the evening, in Claude, in your repo:

    /night-flow:prep

Prep is a chat with Claude. It reads your open tickets, asks about anything unclear, and agrees tonight's set with you.

Then in a terminal:

    night-flow start

The script creates the night branch, `night/<date>`: a branch off your default branch that only this night's PRs merge into.

In the morning, in Claude:

    /night-flow:morning

It shows the night's report and points you at the PR the night opened from the night branch into your default branch, a draft with CI already run; once you've checked it, it marks it ready. If the night is still running, it says to wait. If it was cut off (a crash, a dead battery), it offers `night-flow start --resume`, which continues it.

## What it won't do

- Touch your default branch. You merge the night branch yourself.
- Let Claude push, merge or edit issues. Only the script does that.
- Merge anything CI didn't check.
- Stop the whole night for one bad ticket. That ticket stops with the reason on its issue, and the rest go on.

Every setting, label, command and stop rule: [reference](plugins/night-flow/README.md).
