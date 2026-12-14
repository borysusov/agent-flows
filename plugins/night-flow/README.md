# night-flow reference

Install and the nightly flow are in the [root README](../../README.md). This page lists every setting, label, command and stop rule.

Two words run through this page. **Script** is the plain Python command: deterministic, so the same input gives the same result every time. **Claude** is one fresh `claude -p` run for one step: the test writer (and its one answer to a test-wrong), the implementer, the ticket review and its fix, a rebase on conflict, a CI fix, and the night review and its fix. The script decides everything else: what runs, when, whether a result counts, and when to merge or stop.

The live board, night.log and the report name each agent by what it does: the test agent (the test writer), the code agent (the implementer), the ticket review agent and the review fix agent, the CI fix agent, the rebase agent, and the night review agent and night fix agent. A running agent's row on the board shows the last command it started, such as `$ npx playwright test`.

## Setup

None beyond the install. `/night-flow:prep` installs the short `night-flow` command in `~/.local/bin` if it's missing, and `night-flow start` runs on a GitHub repo as it is ([principle 2](PRINCIPLES.md)).

## How a PR merges

All script: no Claude run decides a merge.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/ticket-dark.svg">
  <img alt="One ticket: grey script steps and coral Claude steps, from the queue to the merge, with a CI fix and a rebase going back to the push." src="../../docs/images/ticket.svg" width="680">
</picture>

The script merges each night PR itself. It waits for every check that runs on the PR's head commit, plus any check a ruleset or classic branch protection on the night branch requires, and merges once they have all passed on two polls in a row with no workflow run for that commit still queued or running (a job with `needs:` shows its check only once the job it waits on is done). The merge names that commit (`gh pr merge --match-head-commit`), so a push in between makes it wait again. It uses rebase merging, or squash, then a merge commit, if the repo doesn't allow rebase, and says which in the log. If GitHub refuses the merge because the PR conflicts, the ticket rebases (a rebase try) and its CI runs again; if it is only behind the night branch where a rule asks for up-to-date branches, it rebases the same way with no rebase try. If a rule blocks it (a required review, signed commits: "the base branch policy prohibits the merge"), the ticket stops at once with GitHub's reason and takes no rebase try.

- **CI on GitHub is required.** A night starts only when a GitHub Actions workflow runs on its PRs: one whose `pull_request` trigger covers PRs into `night/**`, or whose `push` trigger covers `ticket/**` branches. Without one, `night-flow check` and `start` stop with one line. It names each workflow whose `pull_request` branch filter (`branches:` or `branches-ignore:`) leaves out `night/**` and the one-line edit to it, or else says to add a workflow that runs on pull requests. With one, they name the workflows that count. Whenever the night starts (also when `requiredChecks` lifts that stop), they warn about each workflow whose `pull_request` branch filter leaves out `night/**`, with the same edit, since ticket PRs merge without it; a workflow scoped that way on purpose (`release/**`, a slow e2e kept to `main`) gets this warning on purpose, and one that runs only on closed or labeled PRs (its `types:` name neither `opened` nor `synchronize`) gets none.
- **CI decides, not this machine.** night-flow runs no tests on this machine to decide a merge: a PR merges when its checks pass.
- **A red check** is re-run one time (a flaky test turns green), after its workflow run has finished, then gets up to `maxFixTries` Claude CI fix runs. A red commit status or another app's check has no run to re-run, so its fix runs start at once.
- **A CI fix may not change a test that was there before the ticket**, Jest snapshots included. So a stale snapshot stops the ticket, and you update it.
- **A slot is one of the tickets that run at once** (3 by default). While a PR waits on CI, its ticket gives up its slot, so the next ticket's agents run meanwhile. The waiting ticket's fix or rebase run waits for a free slot (a `night-flow:solo` ticket waits for the machine to itself).
- **No check at all for 5 minutes** (say the workflow's `paths` filter skips the PR): the PR never merges and its ticket stops. Nothing merges untested.

## Config

You rarely need any. Each setting comes from the last place that sets it:

1. the default;
2. what night-flow detects: `requiredChecks` from a ruleset or classic branch protection on the night branch, `setup` from the lockfile at the repo's root (`pnpm-lock.yaml`: `pnpm install`, `package-lock.json`: `npm ci`, `yarn.lock`: `yarn install --frozen-lockfile`, `uv.lock`: `uv sync`, `poetry.lock`: `poetry install`, `requirements*.txt` or `pyproject.toml`: a `.venv` and `pip install`);
3. `~/.night-flow/<owner>-<repo>/config.json`, this repo's settings on this machine, the only settings file. Any key. prep and `night-flow config set <key> <value>` write it (the value as JSON, or a plain string; `null` removes the key).

`night-flow config` prints each setting and where it came from.

### Config keys

| Key | Default | What it does |
|---|---|---|
| `requiredChecks` | every GitHub Actions check on the PR | Checks a PR waits for on top of the Actions checks, from any app (CircleCI, Jenkins): from a ruleset, branch protection and the per-repo file, each adding to the others. A red Actions check always holds the merge. Other apps' checks not named here (Codecov, Vercel) are shown on the board and in the report but don't hold a merge or get a fix run |
| `setup` | `""` | Run once in each new worktree. Found from a lockfile at the repo's root: pnpm, npm or yarn; `uv.lock` (`uv sync`), `poetry.lock` (`poetry install`), `requirements*.txt` or `pyproject.toml` (a venv and `pip install`): a `pyproject.toml` repo installs its `dev` extra (`pip install -e '.[dev]'`), or adds `pytest` when pytest runs its tests, and a `requirements*.txt` repo gets `pytest` added the same way. A Python setup makes the worktree its own `.venv`, and the agents and tests run with it, never with your own venv; a `.venv` one folder down (a monorepo's `api/.venv`) goes on their PATH after it. If it fails on a ticket, the night stops; if it runs over 30 minutes, only that ticket stops. It runs with no stdin, and it and the agent runs get `CI=1`, so test tools skip watch modes and prompts |
| `envFiles` | `[]` | Git-ignored files from your checkout copied into each new worktree, as paths from the repo's root, like `[".env.test"]`. None by default: a local env file may hold real secrets or point at real data. night.log names each one copied; a named file git doesn't ignore, or that is missing, isn't copied, so it can't be committed. Prep asks you before it names one |
| `model` | `"claude-opus-5-5"` | Model for every agent. The `night-flow:model-sonnet` label runs one ticket's test writer, implementer, ticket review and its fix, CI fixes and rebases on Sonnet |
| `maxBudgetUsd` | `5` | Cap per agent run. A run that hits it stops its ticket |
| `maxFixTries` | `2` | Fix runs per kind of problem on a ticket (CI, rebase), and twice that in all (its CI and rebase fixes together; each rebase for a conflict also counts as a rebase try). The ticket review's findings get one fix try of their own, outside that count. `0` stops at the first one, with no review fix |

A bad value stops `night-flow config`, `check` and `start` with one line, and so does a setting night-flow dropped (`testWriter`, `maxTicketFixes`, `models`, `assetsBranch`, `calmCheck`, `calmWaitMinutes`, `gates`, `attribution`, `label`, `portEnv`, `ticketReview`, `copyFiles`, `deadline`, `cap`): the line says what to do instead. Any other unknown key in the per-repo file is ignored, so check the spelling (`night-flow config set` refuses one).

What used to be settings is fixed:

- tickets run 3 at once; a ticket whose PR waits on CI doesn't count. `night-flow start --cap N` changes it for one night;
- the night's label is `night-flow:tonight`. Prep adds it;
- every ticket gets a review before its push;
- every comment and PR body night-flow writes on GitHub says it's from night-flow and ends with `🤖 Written by night-flow, an AI agent workflow`, once;
- agents start no servers and get no ports of their own: e2e and the full suite run in CI. A check prep allows for one ticket (an `Allowed check:` line in its `## night-flow ticket notes` comment) may start the server it needs.

## Ticket labels

Prep proposes these, and adds them once you agree. When a night ends (not after Ctrl+C, which `--resume` continues), the script removes the night's label and these from every ticket in its queue, merged, stopped or not run (a night that stopped keeps them on the tickets it never started, so a rerun picks them up), and deletes each it made (the night's label, `night-flow:*`, and a `lane:*` prep created) from the repo once no open issue uses it. The report says which. Your own labels and the stop label `night-flow:stopped` stay; an issue still carrying `night-flow-stopped` (its old name) gets `night-flow:stopped` instead, and the old label leaves the repo. Prep adds them again for the next night.

| Label | Effect |
|---|---|
| `lane:<name>` | Tickets in one lane run one after another. A ticket with no `lane:*` label is in a lane of its own |
| `night-flow:solo` | Runs with nothing beside it. Later ready tickets start ahead of it for up to 10 minutes; then no new ticket starts, and it starts once the tickets in flight finish. For timing tests, a shared database, or a check CI can't run |
| `night-flow:model-sonnet` | Sonnet for this ticket's test writer, implementer, ticket review and its fix, CI fixes and rebases |
| `night-flow:tests-off` | No separate test writer for this ticket. Prep sets it only when no part of the ticket can be tested automatically, and says why; the implementer still adds a unit test for each new helper or piece of logic. A repo whose tests sit inside its code files (Rust's `#[cfg(test)]` modules) needs it on every ticket: night-flow tells a test file only by its path |

## Commands

- `night-flow start [--cap N] [--resume]`: run a new night. Each start gets its own folder: the date, then `-2`, `-3` for later starts that day. If the latest night was cut off (a crash, a dead battery, Ctrl+C) and has no report, `start` names it and still starts a new night; `--resume` continues the cut-off one instead, after midnight too, and runs its tickets that were in flight again from the start. One stopped during its end goes on from the end chore the stop cut off, so the night review runs once. A night with a report is never continued.
- `night-flow clean [night]`: by hand, remove a finished night's worktrees, logs and status files; its `report.md`, `report.html` and the morning's `morning.md` and `morning-risk.md` stay. You rarely need it: a new `start` deletes the finished nights beyond the 5 most recent, but never one whose morning hasn't run (no `morning.md`), one still running or one that can be resumed.
- `night-flow check`: what would stop a night in this repo, or might hurt it, without starting one. Prep runs it. A repo with no CI on night PRs is a `STOP:` line, and so is a gating check red on the default branch (a job of a workflow that runs on night PRs, or a check named in `requiredChecks`): no ticket can merge while it's red.
- `night-flow config`: print each setting and its source.
- `night-flow config set <key> <value>`: set one for this repo, in `~/.night-flow/<owner>-<repo>/config.json`.
- `night-flow cost`: what this repo's last 3 finished nights cost, one line each; with none, no estimate.
- `night-flow report [date]`: print a night's report and write its page, `report.html` ([the report](#the-report)).
- `night-flow review [date]`: run the night's review and its fix again, then the night PR's CI wait.
- `night-flow setup`: install the short command in `~/.local/bin`. Prep runs it for you.

State, logs and reports go to `~/.night-flow/<owner>-<repo>/<date>/`, never into the repo. Ctrl+C stops every agent; `night-flow start --resume` continues it.

## The report

All script, from the night's files and log; Claude writes none of it. `night-flow report` prints `report.md` and writes `report.html` beside it.

- After the night branch's line, a `Night PR` line gives the night PR and its CI: green, or why it stopped.
- For a night with no end report yet, the first line says whether it is still running, so the report is partial, or was cut off, and whether `night-flow start --resume` continues it.
- The page is one self-contained file (no JavaScript, nothing loaded from outside, light and dark). It has the counts, a card per ticket with each step's time and cost (from `night.log`), a timeline, the night review and its fix, follow-ups, gaps and links to the raw files. `/night-flow:morning` adds its own notes to it.
- `## Follow-ups` lists what agents found outside their tickets, each title once with the tickets that found it. `/night-flow:morning` offers to file each as an issue.
- `night-flow cost` lists the date, the cost of all agent runs and the ticket count of each of the last 3 nights. With no night yet, it says there is no estimate. Prep's likely cost comes from it.

## The night branch

A ticket's issue closes when its PR merges into `night/<id>`, and its branch is deleted on GitHub, so a partial or reopened ticket can run again. Its code reaches the default branch only when you merge the night branch. Until then the report's first line and the end box say `night/<id> isn't on <default> yet`, with its PR. Nothing merges it for you.

## The night PR

When the last ticket ends and one merged, the night reviews the whole night branch, and the night fix's PR merges into it after its CI. Then the script opens one PR from `night/<id>` into the default branch as a draft (a resumed night, or `night-flow review`, uses the one already open), so its CI runs once, on all of the night's work.

- **Its CI wait** is a ticket's, without the merge: it re-runs a failed Actions check once, then runs up to `maxFixTries` CI fix agents, each on a `review-fix/` branch from the night branch whose PR into the night branch merges after its CI, under the same rules (a fix may not change a test that was there at the night start, nor a workflow). night-flow never pushes to the night branch or the default branch. A check already red on the default branch before the night gets no fix, and a required check that never shows on a draft doesn't hold it.
- **A stop leaves the PR open**, a draft: a stopped night fix, CI still red after its fix tries, a conflict with the default branch (the default branch moved; `/night-flow:morning` helps with the rebase) or no CI on the PR. The report's `Night PR` line and the PR's description say why.
- **Its description** is written by the script from the night's files when the night ends: a summary (merged, stopped and why, not started, cost and time, the PR's CI), each merged ticket's before → after with its PR, the decisions the code agents made that their tickets didn't settle (their answer's `decisions`), the risks (red flags the ticket reviews accepted with their reasons, the night review's findings and whether fixed, the by-hand checks), your checklist (each by-hand criterion with its command: one in backticks in the criterion, else its ticket notes' one `Allowed check:` command; then each `Owner check:` line of its latest ticket notes, whatever its criterion says; one line per ticket and check) and the follow-ups. What agents wrote in it, as in every PR body night-flow writes, notifies no one (an `@name` goes in backticks) and closes no issue (a closing keyword before an issue reference gets "issue" after it). A body over 60000 characters is cut, pointing to `report.md`; if the PR still won't open, the report's `Night PR` line says why.
- **`/night-flow:morning` marks it ready** (`gh pr ready`) once you've done the checklist, and helps with a rebase when the PR conflicts. You merge it.

## When a ticket stops

The script decides every stop. A Claude run can only answer that it is blocked, ask a question, or say a test contradicts the ticket; the script reads that answer and stops the ticket.

The rest of the night goes on. A stopped ticket gets a comment (its reason, and the question if an agent asked one) and the `night-flow:stopped` label. When the night ends, the script undoes it: it closes its PR, deletes its `ticket/*` branch and worktree, and unassigns it. The next night then redoes it from the start like any other ticket, and the next prep asks the owner any question it stopped on. A ticket stopped by you (Ctrl+C), or because the terminal closed, is kept for `night-flow start --resume`. A ticket stops when:

- the agent answers `blocked` or asks a question. A `blocked` that `claude -p` forced, because the agent ended its turn to wait for a background command, is night-flow's own failure: that agent runs once more first. Agents run with background commands off and a 30-minute limit on a foreground command, and their rules say to wait for every check;
- an agent answers `test-wrong`: an acceptance test contradicts the ticket (or, from the ticket review, is too slow or at the wrong level). It names both and changes nothing. When the implementer or the ticket review says it, or the CI fix when the only red checks are the test writer's tests, the test writer first gets one try to fix its test or say why it is right, and that agent runs again with the answer; a second `test-wrong` stops the ticket, naming both and the answer. The report lists it on its own;
- the test writer leaves changes it didn't commit, or the ticket review commits (a file its test run rewrote, such as a snapshot, is undone instead);
- the test writer commits a file that isn't a test, or answers `no-tests` without naming, for each criterion not marked by hand, a committed test file on the branch that covers it (a path outside the repo, or a file that isn't a test by its path, counts as none). When it names them, the implementer builds the ticket without new tests, keeping those unchanged, and the PR body and the report list them. When the ticket marks each criterion "by hand" or "manual", the script skips the test writer, the implementer builds the ticket without tests and the report says so;
- a check still fails after `maxFixTries`;
- the ticket review's findings survive one fix try;
- the script can't read the test writer's commits with `git diff`, so it can't tell which lines to protect;
- an agent changed or removed a line the test writer wrote. A test moved unchanged to another file is fine, and so is a test's own timeout added or raised, with its body unchanged (a slow CI runner, #506). In a JavaScript or TypeScript test: `}, 10000)` or `}, { timeout: 10000 })` on a line of its own (only `;` may follow) that closes an `it`, `test`, `describe`, `suite`, `beforeAll`, `beforeEach`, `afterAll` or `afterEach` call opened on the nearest line above with the same indent, or `{ timeout: 10000 }` right after the quoted name of an `it`, `test`, `describe` or `suite` call. In a `.py` file: `@pytest.mark.timeout(N)` on a line of its own, raised, or added right above a decorator, a `def test…` or a `class Test…`. A timeout of 0 means no limit, so adding 0 or changing a 0 still stops, as do a lowered or removed timeout, a timeout inside an options object with other keys, `jest.setTimeout`, a config file's timeout, a timeout on any other call (`waitFor`, `setTimeout`) and every other form. Other lines, in the same test files too, the implementer may change (say the ticket tightens an existing check); the PR and the report list each existing test it changed;
- a CI fix, review fix or night fix changed or deleted a line of a test file (or a conftest, test tool config, fixture, mock, Go `testdata/` file or Jest snapshot) as it was when the night started (its `night-start-<id>` tag), or touched `.github/workflows/`. Tests the ticket, the night or an earlier ticket of the night added it may fix, and new ones add; the ticket review still gets a change to an earlier ticket's test as a red flag;
- its worktree doesn't open. A worktree an earlier night left with the ticket's branch checked out is removed first; one with uncommitted changes is kept, and the stop names its folder;
- the issue was edited after the night started (checked when the ticket starts, and again before its PR merges);
- its branch has a commit night-flow didn't push (a person's), checked before each push and before the merge;
- an agent run hit `maxBudgetUsd`;
- a `claude -p` run failed twice in a row (a crash, the network, an API error): a failed run runs once more after a minute first;
- CI takes over an hour (time spent waiting for GitHub to answer doesn't count), or GitHub refuses to merge a green PR (a rule that asks for a review, say);
- a PR shows no CI check at all for 5 minutes;
- GitHub rejects the push of its branch (a ruleset on `ticket/**` that blocks creating it, force pushes or unsigned commits): the stop gives GitHub's words, and the other tickets go on. A push whose branch moved on GitHub since night-flow's last push stops it too;
- GitHub doesn't answer for an hour (a 5xx, "Something went wrong", a timeout, a network error). Before that night-flow waits: 30 s, 1, 2, 5, then every 10 minutes, each call on its own clock, starting no new ticket meanwhile while the running ones go on, and goes on as soon as GitHub answers; a write, only once a write goes through. GitHub counts as back for a call only once a call of its class (read or write, REST or GraphQL) goes through; a call that still fails while calls of its class go through fails as its own error after a quarter hour. Before it sends a write again, it looks whether the first one went through. A secondary rate limit is waited out as a rate limit: at least a minute. Such a ticket gets one second try once the queue ends: its open PR's CI wait and merge, its PR opened if only its branch was pushed, else the whole ticket again. The second tries go back to the queue and run side by side under the night's cap and lanes, and together they wait at most 30 minutes for GitHub, so they can't add an hour each. A ticket that stopped for its own reasons never does. One still stopped this way at the night's end keeps its branch and open PR on GitHub (the report says "kept for the next night: PR #N, green"), and the next night goes on from them: the open PR retargeted to its night branch, its own commits rebased onto it, and merged once green, or a PR opened from the branch.

## Before the night

`night-flow start` runs the same check as `night-flow check` before any agent runs, and doesn't start on a `STOP:` line. Run `night-flow check` to see it: each `STOP:` or `WARNING:` line says what is wrong and what to do.

It stops when the checkout's `origin` isn't the repo `gh` works on (a fork whose `gh repo set-default` is its upstream, say; origin's name is the one GitHub gives, so a renamed repo's old URL is fine) or there is no `origin`: branches go to origin and PRs to gh's repo. It stops on a ruleset that blocks the night: on the night branch (a required review, creating it, pushing to it, signed commits unless the repo merges by squash), on its start tag, or on `ticket/**` or `review-fix/**` (creating them, pushing to them, signed commits). A ruleset you may bypass or are exempt from doesn't count. A rule that makes PRs into the night branch up to date before they merge is a warning (each merge leaves the other open PRs behind, so they rebase and wait for CI again), and so is one that blocks force pushes on ticket branches (a ticket that rebases after its first push stops).

## When the night stops

No new ticket starts and running ones finish. The night stops when:

- a new issue with the night's label is opened during the night. Other new issues don't stop it: the report lists them under "Opened during the night";
- `setup` fails;
- `claude -p` fails twice in a row and `claude auth status` says it is signed out;
- a usage limit or GitHub rate limit resets more than 5 hours away;
- `gh` is no longer signed in to GitHub;
- GitHub refuses the queue read while no ticket runs.

GitHub not answering never stops the night: once no ticket runs and the queue can't be read, the queue ends and the night's end runs. Any GitHub error not listed above stops its ticket only.

## When someone changes things during a night

- **A ticket's issue text:** the ticket stops before its PR merges, and the report says the issue changed while it ran.
- **A commit on a ticket's branch:** the ticket stops unmerged, and the report names the commit. Nothing else stops.
- **A ticket's PR merged by hand** counts as merged; **closed by hand**, the ticket stops.
- **A commit on the night branch** is allowed: later tickets rebase onto it, and the report notes it.
- Labels, assignees and new comments during a night are not checked.

## What agents can't do

Agents can't run `git push`, `gh pr merge`, `gh issue` or `gh api`. Each `claude -p` may run for at most 3 hours: one that stalls is stopped with what it started, the git lock, rebase or merge it left is undone, and it runs once more, then stops its ticket. They read the ticket from a file the script writes, which only includes comments from people with write access. They start with the repo's own settings, not your personal skills, hooks or MCP servers.

Only the script pushes, and its pushes skip your git pre-push hooks (`git push --no-verify`): CI on the PR runs the checks instead. No commit a night makes is signed, so a gpg or ssh signing prompt can't hold it up.

Each ticket's agents get a temp folder of their own (`TMPDIR`), which the script deletes when the ticket ends. After each agent run, the script stops every process that run left running.

The guard hook blocks the `git push`, `gh pr merge` and `git stash` commands it can see in a Bash call: where the shell starts a command, also behind `git -C`, `env`, a path, `$(...)`, `bash -c` or `eval`, but not in quotes, a heredoc's text or another command's arguments (a script piped into `sh` it can't see). `git stash` is one stack for every worktree, so parallel tickets would share it; only `git stash list` and `git stash show`, which just read it, go through. It also blocks `git reset --hard` and merging the default branch into a branch (the default branch from `origin/HEAD`; main and master when git doesn't say), only in a night: for an agent night-flow started, or in a night's worktree. Your other sessions, in this repo or any other, are left alone. In a session where you ran `/night-flow:prep`, it also blocks any push to the default branch: prep's repo changes go through a PR.

## Requirements and limits

- `gh` 2.94.0 or later, and `gh` and `claude` signed in. For a full night, run `claude setup-token` and export `CLAUDE_CODE_OAUTH_TOKEN`: an interactive login can expire.
- If `ANTHROPIC_API_KEY` is set, the runs bill the API instead of your subscription.
- Python 3.9 or later, no packages.
- It runs on your machine. On a Mac it stops idle sleep with `caffeinate`, but closing the lid still sleeps it, and the night doesn't continue on its own: keep the lid open and the charger in. On a Mac with a battery, `check` and `start` warn about it. Elsewhere, keep it awake yourself (on Linux, turn off suspend).
- Keep the terminal open: closing it, or a dropped SSH connection, stops the night as Ctrl+C does (`night-flow start --resume` continues it). On a remote machine, run the night inside `tmux` or `screen`.
- Nothing caps a whole night's cost. Ten tickets take 30 or more runs, each up to `maxBudgetUsd`.
- Each PR's CI runs against the night branch as it was at push time. Add `night/**` to your CI's push trigger to test the merged result.

## Tests

See [AGENTS.md](../../AGENTS.md#tests-and-lint) for the commands. [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) is the source of truth.
