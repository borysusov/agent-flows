# night-flow

v0.3, experimental. Tested only on a toy sandbox repo so far.

A Claude Code plugin plus a small script that works through a queue of reviewed GitHub issues overnight: one fresh `claude -p` per ticket, one PR per ticket into a night branch, merged by GitHub auto-merge once CI passes. In the morning a human reviews the whole night branch and merges it into `main`.

It follows the shape of Matt Pocock's [`implement-spec`](https://github.com/mattpocock/skills/tree/main/skills/engineering/implement-spec) skill (task graph by "blocked by", fresh agent per ticket, own worktree, integration branch, review at the end). The difference: a script, not a model, decides which ticket is next, how many run at once, when to rebase, when to merge and when to stop.

## Every step, and who does it

The **Kind** column says what does each step:

- **deterministic**: plain code with fixed rules: the script (`bin/night-flow`), the safety hook, or GitHub (your ruleset and CI). The same input gives the same result; no model is involved.
- **LLM agent `<role>`**: a language model working alone: a fresh `claude -p` (Claude Code's non-interactive mode) with one skill or prompt, a dollar cap per run (`maxBudgetUsd`) and a fixed answer (`done`, `blocked` or `question`). Its role picks the model: `models.<role>`, else `model`; a ticket's own labels can change it for that ticket ([Per-ticket labels](#per-ticket-labels)). The script checks what it did before anything ships.
- **LLM, with you**: a skill you run in your own Claude session. It uses that session's model; the config files don't set it.
- **you**: a person decides.

### In the evening

| Step | What happens | Kind |
|---|---|---|
| `/night-flow:prep` | Reads the `ready-for-agent` tickets, checks each one, grills you on what's open, posts your answers and the `## night-flow notes` comment, sets lanes by the files each ticket touches, marks the tickets that must run alone, asks you about tickets that change data outside the repo, suggests the night's `cap`, proposes each ticket's model and test writer. | LLM, with you |
| Tonight's set | You OK the set, its size and the cap; only then prep adds the night's `label`, `lane:*` and the [per-ticket labels](#per-ticket-labels). | you |
| `! night-flow setup` (once) | Writes a `night-flow` launcher to `~/.local/bin` that runs the newest installed version. | deterministic |

### Start of the night (`night-flow start`)

| Step | What happens | Kind |
|---|---|---|
| Check the setup | `.night-flow.json` and `~/.night-flow/config.json` are valid, and `requiredChecks` is set; the repo allows auto-merge and rebase merging; `claude` is signed in; a ruleset on `night/<date>` requires every name in `requiredChecks`. Any failure: one line, exit. Warns if `ANTHROPIC_API_KEY` is set. | deterministic |
| Settings | Prints every setting with its value and where it came from: `default`, `repo`, `laptop` or `flag` ([Two config files](#two-config-files)). | deterministic |
| Labels | Creates (or updates) `night-flow-stopped` and the night's `label`. | deterministic |
| Keep awake | On a Mac, `caffeinate -i` for as long as `night-flow start` runs. | deterministic |
| Night branch | `night/<date>` and the tag `night-start-<date>` at `origin/main`; an existing night branch is reused. | deterministic |
| Snapshot | The open issues with the night's `label`, saved once per date; each one's text is hashed, so a later edit is caught. | deterministic |
| Next ticket | Re-reads the queue at once when a slot frees, and every 5 minutes while a slot is free (a ticket you unblock by hand). Ready: open, labelled, not a spec, unassigned, every "blocked by" closed, no `ticket/<n>-*` branch. Up to `cap` at once, one at a time per `lane:*`; a `night-flow:solo` ticket only when nothing else runs, and nothing beside it. | deterministic |
| New issues | Checked every 5 minutes: any issue created after the snapshot stops the night. | deterministic |
| `deadline` | After it, no new ticket starts; running ones finish. A usage limit or GitHub rate limit that resets after it stops the night instead of waiting. | deterministic |
| Live view | In a terminal, one line per ticket below the log, redrawn every second: the running agent and how long it has run, or what the ticket waits for (CI, GitHub to merge, a lane, a rate or usage limit) and for how long. | deterministic |
| Heartbeat | Every 4 minutes, the same lines as plain log lines in `night.log`, and in the terminal when the output is piped. | deterministic |

### Each ticket

| Step | What happens | Kind |
|---|---|---|
| Claim | Assigns the issue to you; a worktree on `ticket/<n>-<slug>` from the night branch. | deterministic |
| Ticket files | Writes `.night-flow/ticket.md`, `spec.md`, `notes.md` and `tonight.md`, with only comments from people with write access. A ticket whose text changed since the snapshot stops. | deterministic |
| `setup` | Your command, once in the new worktree. If it fails, the night stops. | deterministic |
| Acceptance tests | `/night-flow:tests` commits failing tests from the ticket alone. Skipped with `testWriter: false` or the ticket's `night-flow:tests-off`. | LLM agent `tests` |
| Code | `/night-flow:ticket` makes the tests pass, then runs every check the ticket and the repo's rules ask for, fixing a failing one up to `maxFixTries` times. With no test writer it writes the tests first. Last, it writes the PR body to `.night-flow/pr.md` and any images to `.night-flow/evidence/` ([below](#the-pr-body)). | LLM agent `build` |
| Check each agent | New commits, no acceptance test changed ([table below](#what-the-script-checks-after-each-agent)). | deterministic |
| `gates` | Your commands, in the worktree, after the implementer and after each CI fix. | deterministic |
| Gate fix | A gate failed: up to `maxFixTries` runs for the ticket in all. | LLM agent `fix` |
| Images | Pushes the images in `.night-flow/evidence/` to `assetsBranch` under `<n>/`, and nothing else. | deterministic |
| Ticket review | `/night-flow:ticket-review` reads only this ticket's diff, the ticket, `spec.md` and `notes.md`, runs the tests, checks each acceptance criterion for a test, and reviews on two axes, standards and spec. It changes nothing. Skipped with `ticketReview: false`. | LLM agent `review` |
| Review fix try | The review has findings: one fix run (none with `maxFixTries: 0`), the `gates` again, then a second review of only those findings. Any that still stand stop the ticket, with the findings as the reason. | LLM agent `fix`, then `review` |
| Rebase | `git rebase` onto the night branch. | deterministic |
| Rebase conflict | Resolves it: up to `maxFixTries` runs per conflict. | LLM agent `fix` |
| Push and PR | Pushes `ticket/<n>-*`, opens a PR into `night/<date>` with the agent's body, turns on auto-merge (`--rebase`). | deterministic |
| CI | Your required checks run on the PR. A red one is re-run once. | deterministic (GitHub, then the script) |
| CI fix | Still red after the re-run: up to `maxFixTries` runs, then the gates again. | LLM agent `fix` |
| Merge | The ruleset waits for green required checks; auto-merge merges. | deterministic (GitHub) |
| Wait | Checks the PR every 10 seconds, one GitHub call each. A conflict with the night branch: rebase again. Green and `CLEAN` but still not merged a minute later: the script merges it itself (`gh pr merge --rebase`, once). Closed without merging, green but stuck for 12 minutes, or CI over an hour: the ticket stops. | deterministic |
| Close | Closes the issue with a comment (issues don't auto-close on a non-default branch). | deterministic |
| Stop | A stopped ticket gets a comment with the reason and `night-flow-stopped`; it stays assigned and its worktree stays, also after the night ends. | deterministic |

### End of the night

| Step | What happens | Kind |
|---|---|---|
| Review setup | If any ticket merged: a worktree of the night branch, and your `setup` in it, so the review can run the tests. If `setup` fails, the review reads the code only and `review.md` says so. | deterministic |
| Review | `/night-flow:review` runs the test suite, checks each item of the spec's testing section and each ticket's acceptance criteria for a test, and reads the whole night's diff on two axes, standards and spec. It changes nothing and returns its findings as a list. | LLM agent `review` |
| Review fix | If there are findings: `/night-flow:fix` fixes what it safely can on `review-fix/<date>-<time>`, runs the full test suite before it answers, and lists what it leaves (also any fix that would change stored data or an API answer the spec didn't ask for). Not run if `setup` failed. | LLM agent `fix` |
| Ship the fix | The same checks as a ticket, then a PR into the night branch, merged on green CI, with fix tries. | deterministic |
| Clean up | Removes the worktrees in the night's `wt/` folder, all but a stopped ticket's. Their local branches stay. | deterministic |
| Report | `report.md`: merged, stopped (with reasons), not started (with why, when the queue knew), cost per run and time per ticket, the review, each finding fixed or left, and the night's [gaps](#gaps). Printed at the end. | deterministic |

### In the morning

| Step | What happens | Kind |
|---|---|---|
| `night-flow report [date]` | Prints a night's report. | deterministic |
| `night-flow review [date]` | Runs the review and its fix again, or for the first time. | deterministic; starts the `review` and `fix` agents |
| `/night-flow:morning [date]` | Shows the report with its [gaps](#gaps) (runs the review if it's missing), says what each stopped ticket needs from you, splits the night's diff into "read these lines" and "routine", answers questions, runs a retro that proposes checks from the night's lessons, offers the PR `night/<date>` → `main`. | LLM, with you |
| Retro tickets | You pick which of the retro's proposals become issues; the morning files only those. | you |
| Merge into `main` | You review and merge the night. | you |

### Always

| Step | What happens | Kind |
|---|---|---|
| Agent limits | Every `claude -p` runs without `git push`, `gh pr merge`, `gh issue` and `gh api`, with the repo's settings only and a `maxBudgetUsd` cap. | deterministic |
| Safety hook | Blocks `gh pr merge --admin`, merging `main` into a branch, `git reset --hard` and some force pushes, in every session with the plugin, the night's agents too. | deterministic |
| Ctrl+C | Stops every agent, marks the tickets in flight `stopped`, prints how to retry them. | deterministic |
| GitHub errors | Every `gh` call waits out a rate limit and retries a network error or a GitHub 5xx ([below](#when-a-ticket-stops-when-the-night-stops)). An unexpected error still ends with the report. | deterministic |

## How a night runs

1. `night-flow start` creates `night/<date>` from `main` and tags it `night-start-<date>`.
2. It snapshots the open issues with the night's `label`, the ones `/night-flow:prep` checked with you this evening. Only those run tonight; a spec (an issue with sub-issues, or labelled `spec`) never runs as a ticket.
3. A ticket is ready when: it's open, labelled, unassigned, all its "blocked by" issues are closed, and no `ticket/<n>-*` branch exists. Up to `cap` tickets run at once; tickets with the same `lane:*` label run one after another. A ticket labelled `night-flow:solo` starts only when no other ticket runs, and no other ticket starts until it ends, its CI waits and fix runs included. Meanwhile the tickets after it in the queue go ahead, so a solo ticket often runs last.
4. For each ticket, in its own worktree: claim it (assign); a test writer (`claude -p "/night-flow:tests <n>"`) commits failing acceptance tests from the ticket alone (unless `testWriter` is `false`, see Setup); a separate implementer (`claude -p "/night-flow:ticket <n>"`) makes them pass, and the ticket stops if it changed those tests; run any extra `gates`; a fresh reviewer (`claude -p "/night-flow:ticket-review <n>"`, unless `ticketReview` is `false`) reads only this ticket's change, and its findings get one fix try; rebase onto the night branch, push, open a PR into `night/<date>`, `gh pr merge --rebase --auto`.
5. GitHub merges the PR when the required checks pass. The script closes the issue (issues don't auto-close on non-default branches) and picks the next ticket. A freed slot starts the next ready ticket at once, not on the next poll. After the `deadline` (if set) no new ticket starts; running ones finish, and the report lists the rest as "Not started: deadline".
6. When nothing is left, the script runs `setup` in a worktree of the night branch and a review agent (`/night-flow:review`) starts there as soon as the last ticket finishes. It runs the test suite, lists each item of the spec's testing section and each ticket's acceptance criteria with the test that checks it (or "no test"), and reviews the whole night branch on two axes, standards and spec. It returns its findings as a list. The review goes into the report, which the script prints. If `setup` failed, the review reads the code only, `review.md` starts by saying so, and no fix agent runs.
7. If the review has findings, one fix agent (`/night-flow:fix`) works on a `review-fix/<date>-<time>` branch from the night branch with the findings numbered, the spec and tonight's tickets. Behaviour stays the same except for a spec bug, which gets a failing test first; a fix that would change stored data or an API answer is left unless the spec asks for it. It never edits existing tests, runs the full test suite before it answers, and lists back each finding it can't fix safely. The script checks it like a fix agent (no acceptance test of tonight's tickets touched, `gates` pass), then ships it like a ticket: a PR into `night/<date>`, merged only on green CI. The report marks each finding fixed or left, or says why the fix stopped. No findings, no fix agent.

The script checks each PR every 10 seconds (`NIGHT_FLOW_POLL=<seconds>` changes it), with one GitHub call each, and looks for new issues every 5 minutes, so a night stays far under GitHub's 5,000 calls an hour.

In the terminal, `night-flow start` first says where the night's log and state are and that Ctrl+C stops the night. Below the log lines it keeps a live view, redrawn in place 4 times a second (#83): a header with the night's progress, then a block per ticket, running ones first, then waiting and queued ones, then done ones:

```
night-flow · o/books · night 2026-12-06 · cap 2 · claude-opus-5-5
███▓▓▓▒▒▒▒▒▒▒░░░░░░░  1/6 merged · 2 running · 1 waiting · 1 stopped · 43m 00s · $4.10

▶ #14 Search  sonnet · tests-off · 10m 20s · $1.20
    ✓ setup                        41s
    ✓ tests                        3m 40s
    ⠋ build                        1m 05s
▶ #17 Export  PR #41 · 12m 00s
    ⠋ waiting for GitHub to merge  30s

◷ #15 Dark mode  waiting for a lane (lane:ui)  7m 00s
· #16 Reading goals

✓ #11 Login page  PR #31  14m 00s · $2.10
✗ #12 Fix totals  9m 00s · $0.80
    agent says question: Which currency?
```

A running ticket shows its labels (`sonnet`, `tests-off`, `solo`), its time and cost so far, its last finished steps with how long each took, and its current step with a spinner and a timer: an agent (`tests`, `build`, `review`, `fix`, `rebase`), `setup`, a gate, `rebase`, `push`, `waiting for CI` or `waiting for GitHub to merge`. A ticket that is ready but not started says what it waits for: a lane, a free slot, or a solo ticket. Merged is a green ✓, stopped a red ✗ with its reason on the next line, waiting yellow, queued dim. The night's review and its fix show under the header as `night`; a wait between tickets (a GitHub rate limit, or a usage limit: `queue usage limit: no ticket starts before 05:00`) as `queue`. When the night ends, a box under the report gives merged and stopped counts, the time, the cost and where the report is.

Each ticket number links to its issue and each PR to itself (OSC 8 links) in terminals known to show them (iTerm2, WezTerm, kitty, VS Code, Ghostty, Windows Terminal, GNOME's); elsewhere a PR shows its URL as text. `NIGHT_FLOW_LINKS=1` or `0` decides instead. `NO_COLOR` turns colours off. The view takes at most two thirds of the terminal's height: past that, the finished steps go first, then the last rows are counted (`… and 4 more rows`). Making the window narrower while it runs can leave a stale copy of it in the scrollback.

When the output is not a terminal (piped to a file), there is no live view: every 4 minutes the same lines come out as plain heartbeat lines, waits on GitHub included: `20:16:02 #4 waiting for CI on PR 12 (6 min)`. `night.log` always gets the plain lines, never the live view. Outside a git repo `night-flow start` prints one line and exits 1.

Ctrl+C stops the night at once: the script stops every running agent (each `claude -p` runs in a process group of its own, which the script ends), marks the tickets in flight `stopped` ("stopped by you", no comment on the issue), and prints them with the commands to retry them in a later night. A ticket whose PR was already open keeps it: auto-merge is on, so it can still merge on green CI, and the printed command closes it. Git and `gh` commands cut short by the Ctrl+C don't count as a ticket error. No traceback. `night-flow start` again continues the night without them.

The agent never pushes or merges: `git push` and `gh pr merge` are disallowed in ticket runs, and auto mode blocks unapproved merges too.

The agent never reads the issue from GitHub either (`gh issue` and `gh api` are disallowed). The script writes it to `.night-flow/ticket.md` in the worktree (git-ignored) with only the comments from people with write access, so on a public repo a stranger's comment can't reach the prompt. Next to it go `.night-flow/spec.md` (the spec the ticket belongs to, same filtering), `.night-flow/notes.md` (prep's shared decisions, see Evening) and `.night-flow/tonight.md` (every ticket tonight), so each agent builds its own ticket as part of the whole: it follows the spec's decisions, reuses shared code, and leaves what a sibling ticket owns alone. If the issue text changed after the night started, the ticket stops: it was reviewed before, not after.

## The PR body

The agent writes a ticket PR's body; the script publishes it. The agent's last step writes `.night-flow/pr.md` by the repo's own PR rules (its PR template, `AGENTS.md`, `CLAUDE.md`), or, with none, a short summary: what changed, and which test covers each acceptance criterion. Images those rules ask for (screenshots, charts) go to `.night-flow/evidence/`, linked from `pr.md` as `evidence/<file>`. `.night-flow/` is git-ignored, so none of it is committed.

Before it opens the PR, the script:

- pushes the png, jpg, gif and webp files in `.night-flow/evidence/` (up to 10 MB each) to the `assetsBranch` branch (default `night-flow-assets`) under `<n>/`, as one commit; it creates the branch as an orphan if it's missing. Nothing else goes to that branch, and no image goes to the night branch;
- builds the body: `Closes #<n>`, then `pr.md`, a line naming any evidence file it didn't publish, then `Opened by night-flow for night/<date>.` With no `pr.md`, the agent's `done` summary takes its place;
- points each `evidence/<file>` link in `pr.md` at `https://github.com/<owner>/<repo>/blob/<assetsBranch>/<n>/<file>?raw=true`. That link also shows in a private repo.

The images go out before the rebase, so a ticket that stops after it leaves them on the branch. The fix agents that run later don't update `pr.md`.

If the push fails, the PR still opens, with the links left as they were and a line saying so.

## What the script checks after each agent

After an agent answers `done`, the script checks:

| Agent | Runs | The script checks after it |
|---|---|---|
| Test writer (`/night-flow:tests`) | after `setup`, in the ticket's new worktree; not with `testWriter: false` | commits that change at least one file. Those files become the ticket's acceptance tests. |
| Implementer (`/night-flow:ticket`) | after the test writer; with `testWriter: false` it writes the acceptance tests first | at least one new commit; no acceptance test changed; every `gates` command passes (a failing one goes to the fix agent). Then the ticket review, or rebase, push, PR, CI. |
| Ticket review (`/night-flow:ticket-review`) | after the implementer and the gates; not with `ticketReview: false`; a second time, on its own findings only, after the fix try | no new commit and no tracked file changed (else the ticket stops). No findings: rebase, push, PR, CI. Findings: one fix try. Findings after the fix try: the ticket stops. Both runs' findings are in `results.json` (`review`, `reviewAfterFix`). |
| Fix agent (ticket review) | once, when the ticket review has findings and `maxFixTries` isn't 0 | no acceptance test changed; every `gates` command passes. It may commit nothing if it finds every finding wrong: the second review decides. Then the second review. |
| Rebase agent | when `git rebase` onto the night branch conflicts; up to `maxFixTries` runs | no acceptance test changed (the ticket's own change to each test file is the same as before the rebase); no rebase left in progress, and the branch now contains the night branch. Then push and CI. |
| Fix agent (CI or gate) | when a required check is still red after one re-run, or a `gates` command fails; up to `maxFixTries` runs per ticket for CI and as many for the gates | at least one new commit; no acceptance test changed. After a CI fix, every `gates` command passes. Then rebase, push, CI. Still red or failing after the last try stops the ticket. |
| Review (`/night-flow:review`) | after the last ticket, if any merged, after `setup` in its worktree; again with `night-flow review` | no checks on the code: its message goes into the report, after its status if that isn't `done`, and after a line saying it didn't run the tests if `setup` failed. A `done` with findings starts the review fix agent. If it hits `maxBudgetUsd`, the report says so; if it crashes, the report comes without it. |
| Review fix agent (`/night-flow:fix`) | after the review, if it has findings and `setup` passed; in the review's worktree, on a `review-fix/<date>-<time>` branch from the night branch | at least one new commit; no acceptance test of tonight's tickets changed; every `gates` command passes. Then rebase, push, PR into the night branch, CI, with fix tries as for a ticket. The report marks each finding fixed or left. |

After Ctrl+C no check runs: the agents are stopped, and their tickets with them.

A failed check gets another try while tries are left. These stop the ticket at once, with no more tries: the agent answers `blocked` or `question`, a fix agent made no commit (except the ticket review's: a second review decides), or an acceptance test changed (the reason names the file). With `testWriter: false` no acceptance test is checked.

The script never runs the tests itself: the required CI checks do. Nothing checks that the test writer's tests failed before the code existed, or that it committed only tests.

## When a ticket stops, when the night stops

A problem with one ticket stops only that ticket (`TICKET STOPPED: …`); the rest of the night goes on. Tickets it blocks stay blocked, since it stays open:

- the agent says the ticket is impossible (`blocked`) or has a question whose answer changes the code (`question`);
- a check the ticket or the repo's rules ask for (an end-to-end run, a comparison with the night branch) still fails after the implementer's `maxFixTries` fixes: it answers `question` with the check, its result and what it tried; a check that can't run on this machine is `blocked` with what's missing;
- the ticket review's findings still stand after one fix try (or at once with `maxFixTries: 0`), with the findings as the reason; the ticket review answers `blocked`, or changes the code;
- a check in the table above fails, once its fix tries are used up;
- the issue text changed after the night started;
- its PR was closed without merging;
- an agent run hits `maxBudgetUsd` (`build agent run hit maxBudgetUsd ($5)`);
- its PR is green but stays unmerged for 12 minutes with nothing changing (the stall limit). A green, `CLEAN` PR that auto-merge didn't merge a minute after its checks passed is first merged by the script, once, with a log line: `PR 13 green and clean but not merged after 60 s, merging`;
- CI takes over an hour.

A problem with the whole night launches no new tickets (running ones finish) and prints `NIGHT STOPPED: …`:

- a new issue was created during the night (unreviewed tickets never run);
- the `setup` command fails in a ticket's worktree (in the review's, the review reads the code only and its fix doesn't run);
- `claude -p` itself fails (signed out, a crash), or any unexpected error;
- the usage limit of your subscription, if it resets too late (below).

A stopped ticket gets a comment with the reason and the `night-flow-stopped` label.

Usage limit: a `claude -p` run refused by your subscription's usage limit is not the ticket's fault, so it isn't `blocked`. The script reads the reset time from the run's answer and logs `#3 build: usage limit, retrying at 05:00; no new ticket starts before`. If the reset comes before the `deadline`, it waits (no new ticket starts meanwhile), then runs the same agent again in the same worktree. If it comes after the `deadline` (and more than 5 minutes away), or more than 5 hours away when no `deadline` is set (a weekly limit), or its time is unknown, the night stops: `usage limit, resets at 05:00, after the deadline 04:30`.

GitHub errors:

- A rate limit: every `gh` call waits until it resets (from `gh api rate_limit`; a minute for a secondary limit) with one line, `GitHub rate limit, retrying at 13:05`, then goes on. If it resets after the `deadline` (or, with no deadline, more than 5 hours away), the night stops: `GitHub rate limit, resets at 13:05, after the deadline 07:00`. A wait of 5 minutes or less is always fine, so a ticket still running after the deadline can finish.
- A network error or a GitHub 5xx: 3 tries, 5 and 10 seconds apart, then it counts as an error. A comment, a new PR and closing an issue are never sent twice: they may have gone through.
- Any other error on a ticket stops the night, as above. One in the queue loop itself stops the agents and writes its traceback to `night.log`; the tickets in flight stop with the label, and the report says why. The terminal shows one line pointing to the log, not a traceback.

## Setup

In the target repo:

- `.night-flow.json` at the root, the team's settings (only `requiredChecks` is required; every key is in [Config keys](#config-keys), and [Two config files](#two-config-files) says which go where):

  ```json
  {
    "label": "night-flow:tonight",
    "maxFixTries": 2,
    "requiredChecks": ["test"],
    "gates": ["npm run perf:check"],
    "setup": "npm ci",
    "testWriter": true,
    "ticketReview": true
  }
  ```
- Night agents run with the repo's settings only (`claude -p --setting-sources project --strict-mcp-config`, night-flow itself loaded with `--plugin-dir`). Your own skills, hooks and MCP servers don't reach them; they were about 18k tokens on every agent start. What the repo needs goes in the repo itself, committed: hooks in `.claude/settings.json` (`settings.local.json` is skipped too), MCP servers in `.mcp.json`, which the script passes with `--mcp-config` so they load without the usual approval. The script doesn't use `--bare`, because that would also skip night-flow's guard hook.
- Repo settings: allow auto-merge and rebase merging.
- A ruleset on `refs/heads/night/**` that requires a PR and your CI checks. `night-flow start` refuses to run without it, because without required checks auto-merge would merge at once.
- Labels: `ready-for-agent` on written tickets; the evening prep puts the night's `label` and `lane:<name>` on the ones that run tonight, and the [per-ticket labels](#per-ticket-labels) it agreed with you. Dependencies use GitHub's "blocked by"; tickets of one spec are its sub-issues (or say `## Parent #N`).

On the machine:

- Optional: `~/.night-flow/config.json`, this laptop's settings for every repo it runs ([Two config files](#two-config-files)):

  ```json
  {
    "cap": 3,
    "model": "claude-opus-5-5",
    "models": { "tests": "claude-sonnet-5-5", "build": "claude-sonnet-5-5" },
    "maxBudgetUsd": 5,
    "deadline": "07:00"
  }
  ```
- `gh` signed in; `claude` signed in (`claude auth status`). For unattended nights, `claude setup-token` and export `CLAUDE_CODE_OAUTH_TOKEN`: an interactive login can expire mid-night.
- If `ANTHROPIC_API_KEY` is set, `claude -p` bills the API instead of your subscription. The script warns.
- Python 3, no packages.

Install the plugin (gives the skills and the safety hook in your sessions):

```bash
claude plugin marketplace add borysusov/agent-flows
```

```bash
claude plugin install night-flow@agent-flows
```

Once, install the short `night-flow` command. The plugin's `bin/` is on PATH only inside Claude sessions, so type this in one:

```bash
! night-flow setup
```

It writes a small `night-flow` script to `~/.local/bin` that runs the newest installed version of the plugin, so it keeps working after a plugin update, and says if `~/.local/bin` isn't on your PATH yet. It never replaces a `night-flow` there that it didn't write.

Then run a night from the root of the target repo, in a normal terminal. On a Mac it keeps the machine from idle sleep itself (`caffeinate` for as long as `night-flow start` runs):

```bash
night-flow start
```

`night-flow start --cap 3` runs at most 3 tickets at once tonight, whatever `cap` says in either config file. Prep prints the start command with the cap you confirmed.

State (worktrees, logs, per-run JSON with cost, report) goes to `~/.night-flow/<owner>-<repo>/<date>/`, never into the repo. When the night ends, the script removes the worktrees in its `wt/` folder, all but a stopped ticket's, so the folder keeps logs and reports.

### Two config files

- `.night-flow.json` at the root of the target repo: the team's settings, committed. It may hold every key.
- `~/.night-flow/config.json` on the laptop that runs the night: this laptop's settings, for every repo it runs. It may hold only `cap`, `model`, `models`, `maxBudgetUsd` and `deadline`: how many tickets this machine runs at once, which models and budget its subscription pays for, and when its owner needs it back. Any other key there stops `night-flow start` with one line.

Each setting comes from the last of these that sets it: the default, the repo's file, the laptop's file, `night-flow start --cap N`. `models` counts as one setting: a laptop file's `models` replaces the repo's whole, so list every role you want there. A missing or empty laptop file changes nothing. `night-flow start` prints every setting with its source (`default`, `repo`, `laptop` or `flag`), and `night-flow config` prints the same list without starting a night; prep shows it to you.

### Config keys

Only `requiredChecks` is required. **Where** says which file may hold the key ([Two config files](#two-config-files)).

| Key | Default | Where | What it does |
|---|---|---|---|
| `requiredChecks` | none (required) | repo | The CI check names a ruleset on `night/**` must require. `night-flow start` refuses to run if one is missing. Which checks a PR waits for is GitHub's call: the script waits on the PR's required checks. |
| `label` | `"night-flow:tonight"` | repo | The label that marks tonight's tickets. Prep puts it on them; `night-flow start` creates it if it's missing. |
| `cap` | `2` | repo, laptop | How many tickets run at once; `night-flow start --cap N` overrides it for one night. Tickets in one `lane:*` still run one after another, and a `night-flow:solo` ticket runs alone. 3 is fine on a 16 GB Mac: each agent takes about 200–400 MB. |
| `model` | `"claude-opus-5-5"` | repo, laptop | The model of every agent role not set in `models`. |
| `models` | `{}` | repo, laptop | One model per role: `tests` (test writer), `build` (implementer), `fix` (gate fix, CI fix, rebase, ticket review fix and review fix agents), `review` (the ticket review and the end-of-night review). A role not listed uses `model`; an unknown role stops `night-flow start`. A ticket's `night-flow:model-sonnet` overrides `tests` and `build` for that ticket. Prep and morning run in your own session and use its model. |
| `maxBudgetUsd` | `5` | repo, laptop | A dollar cap for **each agent run**, not for a ticket or the night: the script passes it to every `claude -p` as `--max-budget-usd`. A ticket that merges takes 3 runs (one fewer with `testWriter: false`, one fewer with `ticketReview: false`) plus one per fix try (two for a ticket review fix try: the fix and the second review), and the night adds the review and its fix. So 10 tickets with no fix tries can cost up to 30 × $5 = $150; nothing caps the night as a whole. A run that hits the cap stops only its ticket: `TICKET STOPPED: #3 build agent run hit maxBudgetUsd ($5)`, with the usual comment and label; the rest of the night goes on. For the review, the report says the review hit the cap; for the review fix, the fix stops. |
| `maxFixTries` | `2` | repo | Agent runs per kind of problem on one ticket: the rebase agent per rebase conflict, the fix agent for red CI and, separately, for failed gates (one count for all of the ticket's gate failures). The implementer also gets this many fixes for each check the ticket or the repo's rules ask for. The ticket review's findings get one fix try at most. 0 stops the ticket at the first problem. |
| `gates` | `[]` | repo | Shell commands run in the worktree after the implementer (or the review fix agent) and after each CI fix, before the push. A non-zero exit gets fix tries, then stops the ticket. |
| `setup` | `""` | repo | One shell command run once in each new worktree (each ticket, and the night review, whose fix works in the same worktree), for example `npm ci`. If it fails on a ticket, the night stops; on the review, the review reads the code without running the tests and the fix doesn't run. |
| `testWriter` | `true` | repo | `false` runs without the test writer: the implementer writes the acceptance tests (by the same rules, committed before the code) and then the code. With no separate test writer there are no tests to guard, so the "no acceptance test changed" checks are skipped. The report and `results.json` (`_night.testWriter`) say which mode the night ran in. A ticket's `night-flow:tests-off` turns it off for that ticket alone; the report shows each ticket's setup. |
| `ticketReview` | `true` | repo | `false` skips the ticket review: each ticket ships after the implementer and the gates, as before. On, a fresh `review` agent reads each ticket's own diff before its push; its findings get one fix try, and any that still stand stop the ticket. It costs one run per ticket, two more for a ticket with findings. |
| `assetsBranch` | `"night-flow-assets"` | repo | The branch the script pushes a ticket PR's images to ([The PR body](#the-pr-body)). Set it to the branch your repo already keeps PR images on. Created as an orphan if missing. `main` and branches under `night/`, `ticket/` and `review-fix/` are refused. |
| `deadline` | none | repo, laptop | A local time, `"HH:MM"`: no new ticket starts after it. It's the first such time after `night-flow start`, so `"07:00"` started at 22:00 means the next morning. Running tickets finish, the review runs, and the report lists the rest as "Not started: deadline". A usage limit or GitHub rate limit is waited out only if it resets before the deadline; with no deadline, only if it resets within 5 hours. |

A wrong `cap`, `model`, `models`, `maxBudgetUsd`, `maxFixTries`, `testWriter`, `ticketReview`, `deadline` or `assetsBranch` in either file, or a file that isn't a JSON object, stops `night-flow start` with one line that names the file. Other keys in `.night-flow.json` are ignored without a warning, so check the spelling.

### Per-ticket labels

Prep proposes them and adds them on your OK; the script reads them when the ticket starts.

| Label | What it does |
|---|---|
| `night-flow:solo` | The ticket starts only when no other ticket runs, and nothing starts beside it until it ends. For tickets that measure timing, use real hardware or real local data, or hold one shared resource (a port, a local database, a service account). |
| `night-flow:model-sonnet` | `claude-sonnet-5-5` for this ticket's test writer and implementer, whatever `model` and `models` say. Its fix agents and the review keep the night's models. |
| `night-flow:tests-off` | No separate test writer for this ticket: the implementer writes the acceptance tests, as with `testWriter: false`. |

Any other `night-flow:` label (apart from the night's `label`) is ignored, with a log line. A ticket without these labels runs on the night's settings as before. On small tickets with exact acceptance criteria, bench round 2 found Sonnet and no separate test writer gave the same quality for much less, so prep proposes them for simple tickets and keeps the defaults for vague or risky ones.

`NIGHT_FLOW_POLL=<seconds>` in the environment (default 10) sets how often the script checks a PR, the deadline and a freed slot.

A grep gate turns a rule into a check. This one fails on a `vi.mock` of the project's own modules (a relative or `@/` path) in any test file of the repo, so one already on `main` stops every ticket:

```json
"gates": ["! git grep -nE 'vi\\.mock\\(.(\\.|@/)' -- '*.test.*' '*.spec.*'"]
```

Project rules stay in the repo's `AGENTS.md` / `CLAUDE.md`.

## Evening

In a Claude session in the target repo: `/night-flow:prep`. It is the gate: only what it labels runs tonight.

- It reads every `ready-for-agent` ticket (and says how many), the specs they belong to and the code they touch.
- It checks every ticket: atomic, checkable acceptance criteria, the interface to test, nothing left open, no one-way door (architecture, ADRs, hard-to-revert migrations go to `ready-for-human`), no duplicate of another ticket (you pick the one to keep; it closes the other), and new code that several tickets share. Shared code with behaviour of its own gets a prefactor ticket the others are blocked by; one with none (an error class, a type) goes into the first ticket that uses it.
- It grills you on everything open (Matt Pocock's `grilling` skill if you have it) and posts your answers as issue comments, which the night's agents read.
- It posts the shared decisions (conventions, shared errors, what a missing record returns, where shared lookups live) as a short comment on the spec issue whose first line is `## night-flow notes`. The script writes the latest such comment from someone with write access to `.night-flow/notes.md` for every agent of a ticket under that spec. The review and its fix agent get the spec and notes of the night's first spec.
- It sets lanes by the files each ticket will likely edit: tickets that share a file share a lane and run one after another, the rest run in parallel, with one line of why per lane.
- It marks the tickets that must run alone, whatever files they touch (they measure timing or performance, check real hardware or real local data, or use one shared outside resource such as a port, a local database or a service account), with one line of why each. On your OK they get `night-flow:solo`.
- It lists the tickets that change data outside the repo, which a night can't easily undo (a local store or database, files in the home folder, a remote service), and asks you about each: run it tonight, or leave it out.
- It suggests the night's `cap`, with one line of why: how heavy each ticket's checks are, how many lanes can really run side by side, and the machine's memory. You confirm or change it.
- It rates each ticket simple, medium or hard, with one line of why, and proposes its setup: `night-flow:model-sonnet` for simple tickets, `night-flow:tests-off` for small ones with exact acceptance criteria. You confirm or change each row.
- It proposes tonight's set (you decide its size; it lists what it leaves out and why), and on your OK labels them with the night's `label`, `lane:*` and the per-ticket labels, then prints the start command with the cap you confirmed, `night-flow start --cap <n>`, with `! night-flow setup` before it if the short command isn't installed yet. After that, nothing needs you until morning.

## Morning

In a Claude session in the target repo: `/night-flow:morning` (or `/night-flow:morning <date>`). It shows the report (merged, stopped, not started, cost per run from `total_cost_usd`, each ticket's setup such as `[tests claude-opus-5-5, build claude-opus-5-5]` or `[no test writer, build claude-sonnet-5-5]`) with the night's review of `night-start-<date>..night/<date>` and its gaps, says what each stopped ticket needs from you, answers questions about the findings, and offers to open the PR `night/<date>` → `main`. You merge it.

Then it splits the night's diff into two buckets, so you read closely only where it matters:

- **Read these lines**: each risky hunk with one line of reason: a review finding points at it, a test was deleted or weakened, it touches data, auth, money, concurrency, a public API or a dependency, no test covers it, or the ticket didn't ask for it. In doubt, a hunk goes here.
- **Routine**: one line per file for the rest; skim it.

It builds the split from what the night recorded (each ticket's PR and acceptance tests, the reviews' findings, the night review's "no test" items) and saves it as `morning-risk.md` in the night's state folder, so a problem found later can be checked against its bucket.

When you're done reviewing, a **retro** reads the night's lessons: each stop's reason, the ticket reviews' and the night review's findings, red gates and CI, rebase conflicts, and the runs' errors, denied tools and outliers in cost or turns (with a run's transcript, if it holds a lesson). For each, it proposes the change to this repo's agent environment that would have stopped it, preferring a deterministic check (a lint rule, a test, a CI job, a hook) over a rule in the coding standards, and a rule over a line in AGENTS.md. Each proposal has its evidence and a ready ticket title. Nothing is applied: the morning files as issues only the proposals you OK. Lessons about night-flow itself are listed apart, or left out when the report has a `## Gaps` section that already lists them. It follows Matt Pocock's [`retro`](https://github.com/mattpocock/skills/tree/main/skills/engineering/retro) skill and carries what it needs, so the target repo doesn't need that plugin.

`night-flow report [date]` prints the report alone. `night-flow review [date]` runs the review again, and the fix agent on its findings (or both for the first time, if the night ended before them).

### Gaps

The report ends with `## Gaps`: what the night shows about night-flow itself, so a gap is found the morning after, not by chance. The script finds them in the night's own files (`results.json`, `night.log`, `runs/`, `fix.json`, `review.md`, `snapshot.json`); no agent runs for it, so finding a gap, its check and its ticket title cost nothing and read the same every morning. With nothing wrong, the section says `None`.

Each gap is one kind of problem, with:

- its evidence: one line per ticket or event, pointing at the `night.log` line (by its time), the run file under `runs/`, the PR or `results.json`;
- one way to check it on the real case;
- a proposed ticket title for night-flow.

Nothing is filed: open the tickets you want in agent-flows yourself. The heading is always `## Gaps`; `/night-flow:morning` shows the section with the report, and its retro leaves these lessons to it.

| Gap | Found from |
|---|---|
| A ticket stop | its reason in `results.json`, sorted by the script's own words at its start, never by the agent's message after them: a question or blocker that prep let through, red CI, a gate, a rebase conflict, a green PR that never merged, slow CI, `maxBudgetUsd`, the ticket review, a changed acceptance test, no commits, an edited ticket. "Stopped by you" is no gap. |
| A night stop | `_night.stops`: an unexpected error (one that names a rate limit counts as GitHub's), GitHub's rate limit, a usage limit, new issues, a failed `setup`. The ticket it stopped on counts once, under the night. |
| A ticket still `running` | `results.json`, when the night's process (`_night.pid`) no longer runs: the night died without a report of its own. While the night runs, `night-flow report` shows no such gap. |
| Fix tries and waits | `night.log`: CI red and its re-run or fix tries, gate fix tries, PR conflicts and rebase agent tries, a green PR the script merged itself, GitHub rate-limit waits, retries and failed calls, usage-limit waits (the review's too), unknown labels, an `ANTHROPIC_API_KEY` warning, images not published, the review reading only, failing or stopping. |
| The review or its fix didn't finish | `review.md` that starts with a status other than done, and `fix.json` |
| A refused tool | `permission_denials` in a run file |
| A ticket that never started | `_night.notReady`, why each candidate couldn't start at the last queue read: closed, label gone, a spec, assigned, an old branch, or blocked by an issue outside tonight's queue. One blocked only by tonight's tickets is no gap of its own. A ticket with no reason is a gap unless the night stopped, passed its deadline or died. A snapshot of 500 tickets, the most it reads, is a gap too. |
| An outlier | a ticket's cost (its runs' `total_cost_usd`) or time (`night.log`, from its start to its merge or stop) over twice the night's median and at least $1 or 15 minutes above it; with 3 tickets or more. |

A gap with more than 10 lines of evidence shows the first 10 and counts the rest. A log line with more lines after it (a traceback, gh's or a gate's output) is read as one.

Limits: each check is fixed text per kind; the evidence names the real ticket, PR and log line to run it on. Prep labelling too few tickets doesn't show in the night's files; a full snapshot of 500 does. A night from before 0.4.3 has no `_night.pid`, so its tickets left `running` count as unfinished.

## Known limits

- Each PR's CI runs against the night branch as it was when the PR was pushed. Two tickets merged close together are never tested together until something runs CI on the night branch. Add `night/**` to your CI's `push` trigger, or turn on "require branches to be up to date" (slower: every merge forces a rebase and re-run).
- Running `night-flow start` again on the same date continues that night: same snapshot, finished and stopped tickets are skipped.
- A stopped ticket stays assigned with its worktree kept under `~/.night-flow/…/wt/<n>` for inspection; unassign it to let a later night retry.
- The loop runs on your machine: if it sleeps or the login expires, the night stops.
- The script runs one git command at a time (ticket worktrees share one `.git`), but git commands the agents run inside `claude -p` don't wait for that lock. A rare collision fails with a git "lock exists" error, never corrupts the repo, and the agent usually retries. Fix if it ever shows up: an OS file lock (`fcntl.flock`) shared by the script and a small `git` wrapper that a hook routes the agents' git commands through.
- Only `gh issue` and `gh api` are blocked for the agents; on a public repo an agent could still open the issue page on the web. The prompt tells it not to.

## Tried on

[borysusov/night-flow-sandbox](https://github.com/borysusov/night-flow-sandbox), 2026-12-04, Opus, cap 2: 5 tickets in 2 lanes with blockers. 4 merged into the night branch, each a few seconds after its `test` check passed. The deliberately impossible ticket stopped the night with the agent's reason on the issue. A new issue filed mid-night stopped the next run. About 4 minutes and $1.26 (notional) for the night, $0.65 for the morning review.

## Safety hook

In every session with the plugin enabled, a `PreToolUse` hook blocks: `gh pr merge --admin`, merging or pulling `main` into a branch, `git reset --hard`, and force pushes to `main` or `night/*` (and force pushes without a branch name).

## Tests

```bash
python3 -m unittest discover -s plugins/night-flow/bin
```

## Changes in 0.4.0

- GitHub errors never end a night silently: `gh` retries, a rate limit is waited out with a plain line, fewer GitHub calls, and an unexpected error still writes the log, report and stop labels (#58).
- A green, clean PR that auto-merge forgot gets merged; a PR stuck past the stall limit stops its ticket, not the night (#59).
- An agent run that hits `maxBudgetUsd` stops only its ticket (#52); a usage limit that resets before the `deadline` is waited out (#8).
- Prep: the night's `label` from `.night-flow.json`, counts from a command, `maxBudgetUsd` explained per run, a quiet setup check (#53).
- Prep marks tickets that must run alone (`night-flow:solo`), asks about tickets that change data outside the repo, and suggests the night's `cap` (#56).
- Prep proposes a model and test writer per ticket (`night-flow:model-sonnet`, `night-flow:tests-off`); the report shows each ticket's setup (#62).
- The ticket agent runs every check the repo and ticket ask for, and writes the PR body and evidence images; the script publishes them, images on `assetsBranch` (#57, #54).
- A review per ticket before its push, with one fix round (`ticketReview`, on by default) (#7).
- The night review installs dependencies, runs the tests and checks the spec's testing items (#60).
- A live view per ticket in the terminal, waits on GitHub included (#63).

## Changes in 0.3.0

- `deadline`: after this local time no new ticket starts; running ones finish (#15).
- `night-flow setup` installs a short `night-flow` command; on a Mac, `night-flow start` keeps the machine awake itself (#16).
- Friendlier terminal output: where the log is, a heartbeat per running agent, a clean Ctrl+C that stops every agent, one line outside a git repo (#17).
- Prep says how many tickets are ready and flags duplicates; you decide tonight's set size (#12).

## Changes in 0.2.0

- One fix agent acts on the night review's findings (#19).
- Agents start with the repo's settings only, not your own skills, hooks and MCP servers (#20).
- Prep owns what tickets share: prefactor tickets and a `## night-flow notes` comment (#21), and sets lanes by the files tickets touch (#25).
- Leaner acceptance tests: one per criterion, no mocks of the project's own modules (#22).
- A model per agent role: `models` (#23).
- Less waiting between CI, tickets and the review (#24).
- Skill lines that changed nothing are gone; the README has a table of checks per agent (#26).
- CI runs the tests, ruff and the guard hook tests (#27), now also on `bin/night-flow` (#34); the repo has a short `AGENTS.md` (#28).
- `maxFixTries` (default 2): more than one try for the rebase agent and the fix agent, failed gates get fix runs too, and a rebase agent that changes an acceptance test stops the ticket (#18).
- `testWriter: false` runs without the separate test writer (#45).

## Later (not built)

- Reusable lane worktrees that keep `node_modules`.
- Free the slot while a PR waits for CI.
- Re-run a few finished tickets as a benchmark before a night on a new model.
- Resume a stopped night; a live dashboard; running on a CI runner instead of a laptop.

Ideas with more detail are open issues in this repo.
