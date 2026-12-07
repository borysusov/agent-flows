# night-flow reference

Install and the nightly flow are in the [root README](../../README.md). This page lists every setting, label, command and stop rule.

## Setup

None beyond the install. `/night-flow:prep` installs the short `night-flow` command in `~/.local/bin` if it's missing, and `night-flow start` runs on a GitHub repo as it is: no ruleset, no repo setting, no file in the repo.

## How a PR merges

The script merges each night PR itself. It waits for every check that runs on the PR's head commit, plus any check a ruleset or classic branch protection on the night branch requires, and merges once they have all passed on two polls in a row. The merge names that commit (`gh pr merge --match-head-commit`), so a push in between makes it wait again. It uses rebase merging, or squash, then a merge commit, if the repo doesn't allow rebase, and says which in the log. If GitHub refuses the merge (a rule that asks for a review, say), the ticket stops at once with GitHub's reason.

CI on GitHub is optional: a PR merges when its checks pass, and a PR with no CI runs the repo's tests on this machine instead (the `gates` setting, or the repo's own test command); with nothing to run, it never merges. A failing check is re-run once, then gets `maxFixTries` fix runs. While a PR waits on CI its ticket gives up its slot: the next ticket's agents run meanwhile, and the waiting ticket's fix or rebase run waits for a free slot (a solo one for the machine to itself). A PR that shows no check at all for 5 minutes (1 minute in a repo with no GitHub Actions workflow) counts as having no CI: the `gates` run on this machine instead, or with none set, the repo's own test command (`package.json`'s `test` script, `cargo test`, `go test ./...`, `pytest` with a `tests/` folder, `make test`). The PR merges only if that passes; with nothing to run it never merges, and the ticket stops. Nothing merges untested. `night-flow config` says what would run. The report says so for each such ticket. Make sure your CI runs on pull requests into `night/**` if you want it to check the night's PRs.

## Config

You rarely need any. Each setting comes from the last place that sets it:

1. the default;
2. what night-flow detects: `requiredChecks` from a ruleset or classic branch protection on the night branch, `setup` from the lockfile at the repo's root (`pnpm-lock.yaml`: `pnpm install`, `package-lock.json`: `npm ci`, `yarn.lock`: `yarn install --frozen-lockfile`, `uv.lock`: `uv sync`, `poetry.lock`: `poetry install`, `requirements*.txt` or `pyproject.toml`: a `.venv` and `pip install`), `attribution` from your AGENTS.md or CLAUDE.md;
3. `~/.night-flow/<owner>-<repo>/config.json`, this repo's settings on this machine, the only settings file. Any key. prep and `night-flow config set <key> <value>` write it (the value as JSON, or a plain string; `null` removes the key);
4. `night-flow start --cap N`.

`night-flow config` prints each setting and where it came from.

### Config keys

| Key | Default | What it does |
|---|---|---|
| `requiredChecks` | every GitHub Actions check on the PR | Checks a PR waits for. Set in the per-repo file, only these count, from any app. From a ruleset or branch protection, they count on top of the Actions checks. Other apps' checks (Codecov, Vercel) are shown on the board and in the report but don't hold a merge or get a fix run |
| `label` | `"night-flow:tonight"` | Marks tonight's tickets. Prep adds it |
| `setup` | `""` | Run once in each new worktree. Found from a lockfile at the repo's root: pnpm, npm or yarn; `uv.lock` (`uv sync`), `poetry.lock` (`poetry install`), `requirements*.txt` or `pyproject.toml` (a venv and `pip install`). A Python setup makes the worktree its own `.venv`, and the agents, gates and tests run with it, never with your own venv. If it fails on a ticket, the night stops |
| `portEnv` | `["PORT"]` | Variables that carry each ticket's own free ports, one per variable (`WEB_PORT` and `API_PORT` get two): every agent run and gate in its worktree gets the same ones, and two tickets at once never share one. Your e2e config must read it for parallel e2e runs to stay apart; prep checks |
| `copyFiles` | `[]` | Git-ignored files the tests need (`[".env"]`), copied from your checkout into each new worktree. A path git doesn't ignore isn't copied, with a warning |
| `attribution` | none | The last line of every comment and PR body night-flow writes on GitHub, which also say they're from night-flow. Found in your `AGENTS.md` or `CLAUDE.md` when it asks agents to sign with a line in backticks (or a code block); with none, `🤖 Written by night-flow, an AI agent workflow` |
| `gates` | `[]` | Commands that must pass after the code and after each CI fix. On a PR with no CI, they're its tests |
| `cap` | `2` | Tickets at once on the machine. A ticket whose PR waits on CI doesn't count |
| `model` | `"claude-opus-5-5"` | Model for every agent. The `night-flow:model-sonnet` label runs one ticket's test writer and implementer on Sonnet |
| `maxBudgetUsd` | `5` | Cap per agent run. A run that hits it stops its ticket |
| `maxFixTries` | `2` | Fix runs per kind of problem on a ticket, and twice that in all (its CI, gate and rebase fixes together; each rebase for a conflict also counts as a rebase try). `0` stops at the first one |
| `ticketReview` | `true` | `false`: no review of each ticket before its push |
| `deadline` | none | `"HH:MM"`. No new ticket starts after it; running ones finish |

A bad value stops `night-flow start` with one line, and so does a setting night-flow dropped (`testWriter`, `maxTicketFixes`, `models`, `assetsBranch`, `calmCheck`, `calmWaitMinutes`): the line says what to do instead. Any other unknown key in the per-repo file is ignored, so check the spelling (`night-flow config set` refuses one).

## Ticket labels

Prep proposes these, and adds them once you agree. When a night ends (not after Ctrl+C, which `--resume` continues), the script removes the night's label and these from every ticket in its queue, merged, stopped or not run, and deletes each it made (the night's label, `night-flow:*`, and a `lane:*` prep created) from the repo once no open issue uses it. The report says which. Your own labels and `night-flow-stopped` stay. Prep adds them again for the next night.

| Label | Effect |
|---|---|
| `lane:<name>` | Tickets in one lane run one after another |
| `night-flow:solo` | Runs with nothing beside it: it starts as soon as the tickets in flight finish. For timing tests or a shared port or database |
| `night-flow:model-sonnet` | Sonnet for this ticket's test writer and implementer |
| `night-flow:tests-off` | No separate test writer for this ticket. Prep sets it when every acceptance criterion is by hand |

## Commands

- `night-flow start [--cap N] [--resume]`: run a new night. Each start gets its own folder: the date, then `-2`, `-3` for later starts that day. If the latest night was cut off (a crash, a dead battery, Ctrl+C) and has no report, `start` names it and still starts a new night; `--resume` continues the cut-off one instead, after midnight too, and runs its tickets that were in flight again from the start. A night with a report is never continued.
- `night-flow clean [night]`: by hand, remove a finished night's worktrees, logs and status files; its `report.md`, `report.html` and the morning's `morning.md` and `morning-risk.md` stay. You rarely need it: a new `start` deletes the finished nights beyond the 5 most recent, but never one whose morning hasn't run (no `morning.md`), one still running or one that can be resumed.
- `night-flow check`: what would stop a night in this repo, or might hurt it, without starting one. Prep runs it. When the tests here decide merges (the `gates`, or the test command of a repo with no CI), it says they run on the default branch at start, and that a failure there stops the night before any agent; it doesn't run them.
- `night-flow config`: print each setting and its source.
- `night-flow config set <key> <value>`: set one for this repo, in `~/.night-flow/<owner>-<repo>/config.json`.
- `night-flow report [date]`: print a night's report, and write its page `report.html` beside `report.md`: one self-contained file (no JavaScript, nothing loaded from outside, light and dark) with the counts, a card per ticket with each step's time and cost (from `night.log`), a timeline, the night review and its fix, follow-ups, gaps and links to the raw files. `/night-flow:morning` adds its own notes to it. Its `## Follow-ups` section lists what agents found outside their tickets, each title once with the tickets that found it; `/night-flow:morning` offers to file each as an issue.
- `night-flow review [date]`: run the night's review and its fix again.
- `night-flow setup`: install the short command in `~/.local/bin`. Prep runs it for you.

State, logs and reports go to `~/.night-flow/<owner>-<repo>/<date>/`, never into the repo. Ctrl+C stops every agent; `night-flow start --resume` continues it.

In a terminal, `night-flow start` prints one line (where the log and report are) and then a live board: a header with the repo, night, cap and model and any setting that isn't a default, then a block per ticket. A done ticket's line shows its PR's full URL, which any terminal that makes links clickable opens. The board shows every state, wait, fix try and warning the log has: a stop's full reason (up to three lines, the rest in the report) and what happens next, a queued ticket that won't run tonight and why, a ticket's latest notes, and the night's warnings under the header. At the end it prints only a summary box (each merged PR's URL, each stop's reason), where the page and `report.md` are, and `Next: /night-flow:morning`. Piped to a file it prints every line, then only where the report is, never the report itself.

## The night branch

A ticket's issue closes when its PR merges into `night/<id>`, but its code reaches the default branch only when you merge the night branch. Until then the report's first line and the end box say `night/<id> isn't on <default> yet`, with its PR once one is open; `/night-flow:morning` offers to open it, and helps with a rebase when the default branch moved and the PR conflicts. Nothing merges it for you.

## When a ticket stops

The rest of the night goes on. A stopped ticket gets a comment (its reason, and the question if an agent asked one) and the `night-flow-stopped` label. When the night ends, the script undoes it: it closes its PR, deletes its `ticket/*` branch and worktree, and unassigns it. The next night then redoes it from the start like any other ticket, and the next prep asks the owner any question it stopped on. A ticket stopped by you (Ctrl+C) is kept for `night-flow start --resume`. A ticket stops when:

- the agent answers `blocked` or asks a question;
- an agent answers `test-wrong`: an acceptance test contradicts the ticket. It names both and changes nothing; the report lists it on its own;
- the test writer leaves changes it didn't commit, or the ticket review commits (a file its test run rewrote, such as a snapshot, is undone instead);
- the test writer answers `no-tests` (nothing to test) but a criterion isn't marked by hand. When each one says "by hand" or "manual", the implementer builds the ticket without tests and the report says so;
- a check still fails after `maxFixTries`;
- the ticket review's findings survive one fix try;
- an agent changed or removed a line the test writer wrote. A test moved unchanged to another file is fine. Other lines, in the same test files too, the implementer may change (say the ticket tightens an existing check); the PR and the report list each existing test it changed;
- the issue was edited after the night started (checked when the ticket starts, and again before its PR merges);
- its branch has a commit night-flow didn't push (a person's), checked before each push and before the merge;
- an agent run hit `maxBudgetUsd`;
- a `claude -p` run failed twice in a row (a crash, the network, an API error): a failed run runs once more after a minute first;
- CI takes over an hour, or GitHub refuses to merge a green PR (a rule that asks for a review, say);
- a PR with no CI fails its gates or test command after `maxFixTries`, or has no test command to run.

## Before the night

`night-flow start` checks first, before any agent runs, and `night-flow check` runs the same check without starting: both print the same `STOP:` and `WARNING:` lines, and `check` adds a line for each machine check that passed (short command, `gh` sign-in, CI, the claude token). With no stop, both create the night's label and `night-flow-stopped`. It doesn't start when:

- `claude` is signed out, `gh` is signed out (`gh auth login`), or `gh` is older than 2.94.0 (the first with the issue fields `blockedBy`, `parent` and `subIssuesSummary`);
- a ruleset or classic branch protection blocks the night: a review required to merge into `night/<id>`, or a rule against creating or pushing to it or its `night-start-<id>` tag (unless you may always bypass it);
- GitHub doesn't say which is the repo's default branch, which each night starts from;
- the repo has no CI and no test command (see above).

It warns, one line each, and goes on when the short `night-flow` command isn't installed or isn't on your terminal's PATH, an earlier night branch isn't on the default branch yet (its PR unmerged, or none opened), no workflow runs on pull requests into `night/**`, a queued ticket is assigned to someone else (it won't start; one assigned only to you does), nothing keeps the machine awake, the machine is a Mac laptop (keep the lid open), `ANTHROPIC_API_KEY` is set, the repo doesn't allow rebase merging (night PRs merge another way), the repo has no CI (its PRs merge after the tests run here), or a settings file night-flow no longer reads exists (a committed `.night-flow.json` or `~/.night-flow/config.json`; move its keys with `night-flow config set`).

Then it runs `setup` and the tests (`gates`, or the repo's own test command) once on the default branch, in a worktree of their own, for at most 15 minutes. If they already fail there, each agent gets their output in `.night-flow/already-failing.md` as not its own to fix, and the reviews don't count those failures as findings. When those tests decide merges (the `gates`, or the repo's own test command in a repo with no CI), a failing `setup` or test stops the night before any agent runs, with the command and its last lines: no ticket could merge. Otherwise a failing `setup`, or a run cut off at 15 minutes, is a warning. For a `pyproject.toml` repo, `setup` installs its `dev` extra (`pip install -e '.[dev]'`), or adds `pytest` when pytest runs its tests.

## When the night stops

No new ticket starts and running ones finish. The night stops when:

- a new issue with the night's label is opened during the night. Other new issues don't stop it: the report lists them under "Opened during the night";
- `setup` fails;
- `claude -p` fails twice in a row and `claude auth status` says it is signed out;
- a usage limit or GitHub rate limit resets after the `deadline` (or more than 5 hours away if no `deadline` is set).

## When someone changes things during a night

- **A ticket's issue text:** the ticket stops before its PR merges, and the report says the issue changed while it ran.
- **A commit on a ticket's branch:** the ticket stops unmerged, and the report names the commit. Nothing else stops.
- **A ticket's PR merged by hand** counts as merged; **closed by hand**, the ticket stops.
- **A commit on the night branch** is allowed: later tickets rebase onto it, and the report notes it.
- Labels, assignees and new comments during a night are not checked.

## What agents can't do

Agents can't run `git push`, `gh pr merge`, `gh issue` or `gh api`. They read the ticket from a file the script writes, which only includes comments from people with write access. They start with the repo's own settings, not your personal skills, hooks or MCP servers.

Each ticket's agents get a temp folder of their own (`TMPDIR`), which the script deletes when the ticket ends. After each agent run, the script stops every process that run left running.

The guard hook blocks `gh pr merge --admin`, `git reset --hard`, merging the default branch into a branch, and force pushes to the default branch or `night/*` (the default branch from `origin/HEAD`; main and master when git doesn't say), only in a night: for an agent night-flow started, or in a night's worktree. Your other sessions, in this repo or any other, are left alone. In a session where you ran `/night-flow:prep`, it also blocks any push to the default branch: prep's repo changes go through a PR.

## Requirements and limits

- `gh` 2.94.0 or later, and `gh` and `claude` signed in. For a full night, run `claude setup-token` and export `CLAUDE_CODE_OAUTH_TOKEN`: an interactive login can expire.
- If `ANTHROPIC_API_KEY` is set, the runs bill the API instead of your subscription.
- Python 3.9 or later, no packages.
- It runs on your machine. On a Mac it stops idle sleep with `caffeinate`, but closing the lid still sleeps it, and the night doesn't continue on its own: keep the lid open and the charger in. On a Mac with a battery, `check` and `start` warn about it. Elsewhere, keep it awake yourself (on Linux, turn off suspend).
- Nothing caps a whole night's cost. Ten tickets take 30 or more runs, each up to `maxBudgetUsd`.
- Each PR's CI runs against the night branch as it was at push time. Add `night/**` to your CI's push trigger to test the merged result.

## Tests

```bash
python3 -m unittest discover -s plugins/night-flow/bin
```
