# night-flow

Give Claude your GitHub issues in the evening. In the morning, you get one pull request of tested, reviewed work to check.

A plain script runs the night: it picks the next issue, waits for CI and merges. Claude writes the tests and the code, and a separate Claude run reviews every change. Nothing reaches your default branch until you merge it.

- **Evening:** run `/night-flow:prep` in Claude to agree on tonight's issues, then `night-flow start` in a terminal, and go to bed.
- **Morning:** run `/night-flow:morning` in Claude, read the report, check the pull request and merge it.

night-flow is a Claude Code plugin plus a small Python command, for people who already use Claude Code on a GitHub repo with CI.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/night-dark.svg">
  <img alt="One night. In the evening you and Claude pick the tickets with /night-flow:prep. The script opens the night and runs a queue, one ticket at a time. Then Claude reviews the whole night and fixes what it found, and the script opens the night PR as a draft, waits for its CI and writes the report. In the morning you check and merge it, with /night-flow:morning. Grey is the script, coral is Claude." src="docs/images/night.svg" width="680">
</picture>

## The idea: code checks facts, Claude judges meaning

Most of a night is bookkeeping, and none of it needs an AI. So the work is split in two:

| A plain script | Claude |
|---|---|
| picks the next ticket (a ticket is one GitHub issue) | writes tests for the ticket |
| makes its branch and a separate folder | writes the code until the tests pass |
| lists which test files and check settings changed | reviews the change, and judges whether each of those is right |
| pushes the branch and opens the PR | fixes what the review found |
| waits for every CI check, and re-runs a red one once | fixes CI when it is still red |
| merges the exact commit CI passed on | resolves a merge conflict |
| stops a ticket that can't go on, and quotes why | reviews the whole night, and fixes what it found |
| opens the night's PR and writes the report | |

The script checks only what git and GitHub can prove: a commit exists, a file changed, CI passed on this commit, the PR is merged. It never guesses whether code is good. That is the reviewer's job, and no commit by Claude merges before a review has passed it.

Each Claude step is a fresh `claude -p` run with one job, so the reviewer never sees the author's reasoning, only the result.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/ticket-dark.svg">
  <img alt="One ticket. The script makes a fresh branch and folder. The test agent writes the tests, and the code agent writes code until they pass. The script checks the facts and lists the changed tests. The ticket review reads the diff and that list; its findings go to a review fix agent and back. Then the script pushes, opens the PR, waits for CI and merges into the night branch. A red CI goes to a CI fix agent and a conflict to a rebase agent, and both go back to the review." src="docs/images/ticket.svg" width="680">
</picture>

## An example

Say your repo has three open issues: "Add CSV export", "Show a spinner while saving" and "Fix the date format on invoices".

1. **Evening.** In Claude, run `/night-flow:prep`. It checks the repo, reads the issues, asks about anything unclear ("which date format?") and labels the three for tonight.
2. **Before bed.** In a terminal, run `night-flow start`. Leave the laptop open and plugged in.
3. **Overnight.** The tickets run one after another, each on its own branch. A ticket whose review and CI pass merges into the night branch, `night/2026-12-08`, so the next one starts from its code.
4. **Morning.** Run `/night-flow:morning`. The report says whether you can merge, and if not, why. CSV export and the date format are in one draft PR into `main`, with CI already run. The spinner ticket stopped with a question on its issue: "Which button gets the spinner?"
5. **You decide.** Check the PR and merge it: that closes the two issues. Answer the question on the third, and it can run again tomorrow.

While it runs, the terminal shows where the night is:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/screen-dark.svg">
  <img alt="The live screen in a terminal, with example tickets: the time and cost so far, a progress bar at 2 of 5 done, a line for each ticket (one merged, one stopped with the question 'Which button gets the spinner?', one running in bold, two waiting), the running ticket's steps from tests to merge, and the latest events." src="docs/images/screen.svg" width="680">
</picture>

## What you need

- Python 3.9 or later (no packages).
- `gh` 2.94 or later and `claude` 2.1.280 or later, both signed in.
- CI that runs on pull requests into `night/**`. Nothing merges without a check. A workflow with plain `on: pull_request` is enough; one limited to `branches: [main]` needs `'night/**'` added. Prep checks this and shows you the line to add.
- A machine that stays awake all night. On a Mac: lid open, charger in.
- A budget. Each Claude run is capped at $5 by default, but nothing caps a whole night. A ticket takes at least three runs, so ten tickets take 30 or more.

## Install

    claude plugin marketplace add borysusov/agent-flows
    claude plugin install night-flow@agent-flows

## Use

In the evening, in Claude, in your repo:

    /night-flow:prep

Prep is a chat. It checks that your repo can run a night, reads your open issues, asks about anything unclear, and labels the ones you agree on for tonight.

The first time, it also installs the short `night-flow` command, makes the labels, and proposes the command that installs your repo's packages, like `npm ci`. Once you agree, it saves that for every night.

Then, in a terminal (prep's last message gives the exact command):

    night-flow start

In the morning, in Claude:

    /night-flow:morning

It shows the report, helps you check the night's PR and marks it ready when you say so. You merge it.

If the night was cut off (a crash, a dead battery, Ctrl+C), `night-flow start --resume` goes on from there.

## What it won't do

- Change your default branch. You merge the night's PR yourself.
- Let Claude push or merge. Only the script does that.
- Merge anything no CI check ran on.
- Lose a night to one bad ticket. That ticket stops, says why on GitHub, and the next one starts.

Every command, setting, label and stop: [reference](plugins/night-flow/README.md).
