# night-flow reference

What night-flow is, how to install it and how an evening and a morning go: the [root README](../../README.md). This page has every command, setting and label, and what happens when something goes wrong.

A few words used below:

- **Script**: the plain Python command. It decides what runs next and checks facts.
- **Agent**: one fresh `claude -p` run with one job. The report names each by its job: test agent, code agent, ticket review agent, review fix agent, CI fix agent, rebase agent, night review agent, night fix agent.
- **Ticket**: one GitHub issue in tonight's queue.
- **Night branch**: `night/<date>`, made from your default branch when the night starts. Tickets merge into it. A second night on the same date is `night/<date>-2`.
- **Night PR**: the one pull request from the night branch into your default branch.

## Commands

Run them in a checkout of your repo.

| Command | What it does |
|---|---|
| `night-flow start` | Runs tonight's queue |
| `night-flow start --resume` | Goes on with the latest night, if it was cut off |
| `night-flow report [<night>]` | Prints a night's report: the latest, or the one you name, like `2026-12-08` |
| `night-flow review [<night>]` | Runs the end of a night again, or for the first time if the night stopped early: the night review, its fix and the night PR |
| `night-flow config` | Shows the settings |
| `night-flow config set <key> <value>` | Sets one for this repo; `null` as the value removes it |
| `night-flow setup` | Installs the short `night-flow` command in `~/.local/bin`. Prep runs it for you |

With `--v1` a command runs the code from before 0.13.0. That is for finishing a night it started, and only this release has it.

And two in Claude: `/night-flow:prep` in the evening and `/night-flow:morning [<night>]` after it.

One night runs per repo at a time. While it runs, another `start` or `review` on that repo refuses and names it. Nights of two repos can run side by side.

## Settings

You rarely set one yourself: prep proposes `setup`, asks about `envFiles`, and saves what you agree to. They are in `~/.night-flow/<owner>-<repo>/config.json`, on your machine: night-flow keeps no settings in your repo.

### Config keys

| Key | Default | What it does |
|---|---|---|
| `setup` | `""` | A shell command run in each new worktree before its agents, like `npm ci`. It may take 30 minutes. A Python setup that makes a `.venv` at the worktree's root gets that one used. If the command fails, the ticket stops |
| `envFiles` | `[]` | Git-ignored files copied from your checkout into each worktree, like `[".env.test"]`. None by default, since a local env file may hold real secrets. A file that is missing, or that git doesn't ignore, isn't copied, and the log says so |
| `model` | `"claude-opus-5-5"` | The model of every agent |
| `maxBudgetUsd` | `5` | The most one agent run may spend, in US dollars. A run that uses it up stops its ticket. Nothing caps the whole night |
| `maxFixTries` | `2` | How often it tries each kind of fix on a branch: review findings, red CI, a rebase. With `0`, the first problem stops the ticket |

With no `setup`, agents start in a worktree with nothing installed.

A worktree is a separate folder with its own checkout of the repo, so a night never touches the files you work on.

## Labels

| Label | What it means |
|---|---|
| `night-flow:tonight` | The ticket is in the next night's queue. Prep adds it. It comes off when the ticket merges or stops; a ticket that never started keeps it |
| `night-flow:stopped` | The ticket stopped and needs you. It comes off when the ticket starts again |

An issue labelled `spec`, or one with sub-issues, never runs: it is the plan its tickets belong to, and their agents read it.

## Before the first ticket

`night-flow start` checks five facts, and starts nothing if one is wrong:

1. `gh` is signed in.
2. `claude` is signed in.
3. `origin` is the repo `gh` works on (in a fork, it may not be).
4. The latest commit of your default branch has no failed check.
5. The two labels above exist. Prep makes them.

Then it creates the night branch and the tag `night-start-<date>`, and reads the queue once. The tag marks the commit the night started from, so the night's whole change can be read later; nothing removes it. A ticket you label later waits for the next night.

## The queue

Tickets run one at a time, by issue number, except that a ticket runs after the ones that block it. Each starts from the night branch as the last one left it.

A ticket doesn't start, and the report says why, when its issue is closed or lost its label, something still open blocks it, it is assigned to someone else, or its branch is on GitHub with work night-flow can't tell is its own. A blocker that merged tonight counts as done.

## How a ticket merges

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/ticket-dark.svg">
  <img alt="One ticket: grey script steps and coral Claude steps, from a fresh branch through tests, code, facts, review, push and CI to the merge. A CI fix and a rebase by Claude go back to the review." src="../../docs/images/ticket.svg" width="680">
</picture>

1. **Tests, then code.** The test agent writes tests, and the code agent makes them pass. The script checks that something was committed and nothing was left uncommitted.
2. **Review.** The review agent reads the change with the script's **fact list**: which of the test agent's files, older test files and check settings (lint, types, tests) changed, and in which commits. A later agent may change a test, with a reason; the review judges whether the test still checks as much. Findings go to a fix agent, then the review looks again.
3. **PR and CI.** The script pushes `ticket/<number>` and opens a PR into the night branch. It waits until every check on that commit has finished, whichever app runs it. One waiting for a person's approval, like a deploy, doesn't count. Red GitHub Actions jobs run once more; if CI is still red, a CI fix agent gets the logs.
4. **Conflicts.** When the PR conflicts with the night branch or is behind it, the script rebases it. The rebase agent runs only for conflicts.
5. **Merge.** The script merges the exact commit CI passed on. It uses a rebase merge, or a squash, then a merge commit, if your repo doesn't allow the one before. Your repo's rules hold: if GitHub refuses, the ticket stops with GitHub's words.

What a CI fix or rebase agent commits gets a short review of its own before it merges.

The merged ticket's branch and worktree are removed. Its issue stays open until you merge the night PR.

## The end of the night

If at least one ticket merged:

1. The night review agent reads the whole night's change, looking hardest where tickets meet.
2. A night fix agent fixes what it found. The fix takes the same way in as a ticket: review, a PR into the night branch, CI.
3. The script opens the night PR as a draft and waits for its CI. A red check is re-run, then fixed through a PR into the night branch.
4. The report becomes the night PR's description.

night-flow never merges the night PR. When you do, GitHub closes the issues of its finished tickets. The issue of a ticket that is only partly done stays open: the PR says `Part of` it, not `Closes`.

## What you see

**During the night**, a terminal of at least 60 columns and 20 rows shows the live screen: progress, each ticket, what runs now (in bold) and the cost so far. A smaller one, a file or a pipe gets one plain line per event.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/screen-dark.svg">
  <img alt="The live screen in a terminal, with example tickets: progress and cost, a line per ticket, the running one in bold with its steps, and the latest events." src="../../docs/images/screen.svg" width="680">
</picture>

**In the morning**, the report has, in this order:

- **Your decision**: a question the night review asks you, if it has one.
- **Can you merge?** Yes, or no with each reason.
- **Tickets**: how each one ended. For a merged one: its PR, the choices the agents made that the ticket left open, what to check by hand, what is left if it is only partly done, and any finding left unfixed. For a stopped one: why.
- **The night review**: what it found, and what became of it.
- **Follow-ups**: things agents noticed outside their tickets. The morning offers to file them as issues.
- The cost of all agent runs.

**On your disk**, a night's files are in `~/.night-flow/<owner>-<repo>/v2-<date>/`: `report.md`, `events.jsonl` (the log, one event per line) and the worktrees of tickets that didn't merge. night-flow doesn't delete old nights. Keep the folder of a night with a stopped ticket you want to run again: it is how night-flow knows the ticket's branch is its own.

## When a ticket stops

The night goes on with the next ticket. The stop is always in someone's own words: the agent's, git's, GitHub's or `claude`'s. A ticket stops when:

- an agent has a question, or can't do the work;
- an agent leaves changes uncommitted, or commits nothing where it had to;
- an agent changes a file in `.github/workflows/`: your CI is yours to change;
- review findings, red CI or conflicts are still there after `maxFixTries` tries;
- for 5 minutes no check on the PR runs, passes or fails (a skipped one doesn't count), or CI takes over 3 hours;
- GitHub refuses the merge;
- someone else pushes to the ticket's branch;
- `setup` fails, or an agent run uses up its budget;
- an agent run takes over 3 hours, twice;
- GitHub, git or `claude` keeps failing. The script tries again for about an hour, and waits up to 5 hours for a usage limit to reset. It doesn't wait when that can't help, like when you are signed out.

If the ticket has a PR, that goes back to a draft with the reason as a comment. If not, the comment is on the issue. Either way the work on GitHub stays.

### Run a stopped ticket again

1. Put your answer on the issue, as a comment. Agents read the issue, not the old PR.
2. Label it `night-flow:tonight` again. `/night-flow:morning` offers to do both.

The next night starts it from scratch. It closes the old PR, saying which night replaces it, and the old commits stay readable there. If someone else added a commit to the branch, night-flow leaves it alone and the report asks you to delete the branch first.

## When the night stops

- **Two tickets in a row stop for the same reason** (signed out, say, or no CI): the night ends there. The other tickets keep their label, so fix the cause and run `night-flow start` again. For what did merge, `night-flow review` runs the night review and opens the night PR, and the report can then say yes to "Can you merge?".
- **Ctrl+C, a closed terminal, a crash, a dead battery**: the night is cut off. `night-flow start --resume` goes on from what GitHub shows: a merged ticket is done, an open PR goes back to its CI wait, and a ticket with no PR starts again. Only the latest night can be resumed.
- **An error night-flow didn't plan for**: the same, and the details are in `traceback.txt` in the night's folder.

## What agents can't do

- **Push or merge.** They get no GitHub token and a push address that goes nowhere.
- **Run `git stash`**, which all worktrees share, or `git reset --hard` in a night's worktree. A hook blocks both; `git stash list` and `git stash show` still work.
- **Read strangers' comments.** They see an issue's text and only the comments of people with write access.
- **Use your personal setup.** They start with the repo's own Claude settings and `.mcp.json`, not your skills, hooks or MCP servers.

What an agent leaves running, like a server, is stopped when its run ends. On a Mac, a program that comes with macOS, like `sleep`, can be missed.

The script posts on GitHub from your account. Each comment and PR ends with `🤖 Written by night-flow, an AI agent workflow`. Its own git commands skip your git hooks, and no commit of a night is signed.

## Requirements and limits

- Python 3.9 or later with no packages, `gh` 2.94 or later, and `claude` 2.1.280 or later.
- **CI on pull requests into `night/**`.** `night-flow start` doesn't check this, prep does. Without it the first ticket stops after 5 minutes with no check, and the second one ends the night.
- **It runs on your machine.** On a Mac it stops idle sleep, but a closed lid still sleeps: keep it open and the charger in. On Linux, turn off suspend.
- **Keep the terminal open.** On a remote machine, run the night inside `tmux` or `screen`.
- **A long night can outlast a sign-in.** Run `claude setup-token` and export the result as `CLAUDE_CODE_OAUTH_TOKEN` in the terminal that starts the night.
- **With `ANTHROPIC_API_KEY` set**, the runs bill the API, not your subscription.
- **Cost.** A ticket takes at least three agent runs (tests, code, review), and each fix adds one or two. The report shows what a night cost.

## Working on night-flow

Its rules are in [PRINCIPLES.md](PRINCIPLES.md) and its words in [GLOSSARY.md](GLOSSARY.md). For tests and lint, see [AGENTS.md](../../AGENTS.md#tests-and-lint).
