# night-flow reference

Install and the nightly flow are in the [root README](../../README.md). This page lists every setting, label, command and stop rule.

## Config

`.night-flow.json` in the repo holds the team's settings and may hold any key. `~/.night-flow/config.json` holds one machine's settings and may hold only `cap`, `model`, `models`, `maxBudgetUsd` and `deadline`. The last one that sets a key wins: default, then the repo file, then the machine file, then `night-flow start --cap N`. A machine file's `models` replaces the repo's `models` as a whole.

### Config keys

| Key | Default | What it does |
|---|---|---|
| `requiredChecks` | required | CI check names a ruleset on `night/**` must require |
| `label` | `"night-flow:tonight"` | Marks tonight's tickets. Prep adds it |
| `setup` | `""` | Run once in each new worktree. If it fails on a ticket, the night stops |
| `gates` | `[]` | Commands that must pass after the code and after each CI fix |
| `cap` | `2` | Tickets at once |
| `model` | `"claude-opus-5-5"` | Model for any role not in `models` |
| `models` | `{}` | Per role: `tests`, `build`, `fix`, `review` |
| `maxBudgetUsd` | `5` | Cap per agent run. A run that hits it stops its ticket |
| `maxFixTries` | `2` | Fix runs per kind of problem on a ticket. `0` stops at the first one |
| `testWriter` | `true` | `false`: the implementer writes the tests too |
| `ticketReview` | `true` | `false`: no review of each ticket before its push |
| `assetsBranch` | `"night-flow-assets"` | Where PR screenshots are pushed |
| `deadline` | none | `"HH:MM"`. No new ticket starts after it; running ones finish |

A bad value stops `night-flow start` with one line. An unknown key in `.night-flow.json` is ignored, so check the spelling.

## Ticket labels

Prep proposes these, and adds them once you agree.

| Label | Effect |
|---|---|
| `lane:<name>` | Tickets in one lane run one after another |
| `night-flow:solo` | Runs with nothing beside it. For timing tests or a shared port or database |
| `night-flow:model-sonnet` | Sonnet for this ticket's test writer and implementer |
| `night-flow:tests-off` | No separate test writer for this ticket. Prep sets it when every acceptance criterion is by hand |

## Commands

- `night-flow start [--cap N]`: run or continue tonight's night.
- `night-flow config`: print each setting and its source.
- `night-flow report [date]`: print a night's report.
- `night-flow review [date]`: run the night's review and its fix again.
- `night-flow setup`: install the short command in `~/.local/bin`.

State, logs and reports go to `~/.night-flow/<owner>-<repo>/<date>/`, never into the repo. Ctrl+C stops every agent and prints how to retry the tickets that were in flight.

## When a ticket stops

The rest of the night goes on. A stopped ticket gets a comment and the `night-flow-stopped` label, and it stays assigned with its worktree kept. Unassign it to retry it in a later night. A ticket stops when:

- the agent answers `blocked` or asks a question;
- the test writer answers `no-tests` (nothing to test) but a criterion isn't marked by hand. When each one says "by hand" or "manual", the implementer builds the ticket without tests and the report says so;
- a check still fails after `maxFixTries`;
- the ticket review's findings survive one fix try;
- an agent changed the acceptance tests;
- the issue was edited after the night started;
- an agent run hit `maxBudgetUsd`;
- CI takes over an hour, or a green PR stays unmerged for 12 minutes.

## When the night stops

No new ticket starts and running ones finish. The night stops when:

- a new issue is opened during the night;
- `setup` fails;
- `claude -p` itself fails;
- a usage limit or GitHub rate limit resets after the `deadline` (or more than 5 hours away if no `deadline` is set).

## What agents can't do

Agents can't run `git push`, `gh pr merge`, `gh issue` or `gh api`. They read the ticket from a file the script writes, which only includes comments from people with write access. They start with the repo's own settings, not your personal skills, hooks or MCP servers.

The guard hook blocks `gh pr merge --admin`, `git reset --hard`, merging main into a branch, and force pushes to main or `night/*`, in every session. In a session where you ran `/night-flow:prep`, it also blocks any push to the default branch: prep's repo changes go through a PR.

## Tests

```bash
python3 -m unittest discover -s plugins/night-flow/bin
```
