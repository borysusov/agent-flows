# agent-flows

Claude Code plugins for coding agents that run while you're away. There is one so far: night-flow.

## night-flow

night-flow works through a queue of GitHub issues overnight. Each issue becomes a PR into one night branch. In the morning you review that branch and merge it into `main`.

It's for a developer or small team that writes issues as small, testable tickets and has CI on GitHub.

A Python script runs the night. It picks the next ticket, creates branches, rebases, opens PRs and decides when to stop. Claude only writes tests, code, fixes and reviews, in a fresh `claude -p` for each step. GitHub merges each PR once your required checks pass.

Experimental. Tried on small sandbox repos.

### Install

```bash
claude plugin marketplace add borysusov/agent-flows
```

```bash
claude plugin install night-flow@agent-flows
```

Once, inside a Claude session, install the `night-flow` command to `~/.local/bin`:

```bash
! night-flow setup
```

### Set up a repo

1. Add `.night-flow.json` at the root. Only `requiredChecks` is required:

   ```json
   { "requiredChecks": ["test"], "setup": "npm ci" }
   ```

2. In the repo settings, allow auto-merge and rebase merging.
3. Add a ruleset on `night/**` that requires a PR and the checks in `requiredChecks`. `night-flow start` won't run without it.
4. Label written tickets `ready-for-agent`. Use GitHub's "blocked by" to set the order.

### Evening, night, morning

1. Evening: in Claude, in the repo, run `/night-flow:prep`. It checks each ticket, asks you about anything unclear, and labels tonight's set once you agree. It ends by printing the start command.
2. Night: in a terminal at the repo root, run `night-flow start` and leave it. For each ticket, one agent writes failing tests and another writes the code. A third reviews it, then the script opens a PR into `night/<date>`. A ticket that fails stops on its own, with the reason posted on the issue.
3. Morning: in Claude, run `/night-flow:morning`. It shows the report and the night's review, points to the lines worth reading closely, and offers a PR from the night branch into `main`. You merge it.

### Settings you'll change

| Key | Default | What it does |
|---|---|---|
| `requiredChecks` | required | CI check names the `night/**` ruleset requires |
| `setup` | `""` | Command run in each new worktree, e.g. `npm ci` |
| `gates` | `[]` | Extra commands that must pass before a push |
| `cap` | `2` | Tickets at once. 3 is fine on a 16 GB Mac |
| `model`, `models` | `claude-opus-5-5` | Model for every agent, or per role: `tests`, `build`, `fix`, `review` |
| `maxBudgetUsd` | `5` | Dollar cap per agent run, not per night |
| `deadline` | none | e.g. `"07:00"`: no new ticket starts after it |

`cap`, `model`, `models`, `maxBudgetUsd` and `deadline` can also go in `~/.night-flow/config.json` for one machine. `night-flow config` prints each setting and where it came from. All keys and rules: [plugins/night-flow](plugins/night-flow/).

### Requirements and limits

- `gh` and `claude` must be signed in. For a full night, run `claude setup-token` and export `CLAUDE_CODE_OAUTH_TOKEN`, because an interactive login can expire.
- If `ANTHROPIC_API_KEY` is set, the runs bill the API instead of your subscription.
- Python 3.9 or later, no packages.
- It runs on your machine. On a Mac it keeps the machine awake with `caffeinate`. Elsewhere, keep it awake yourself. If the machine sleeps, the night stops.
- Nothing caps a whole night's cost. Ten tickets take 30 or more runs, each up to `maxBudgetUsd`.
- Each PR's CI runs against the night branch as it was at push time. Add `night/**` to your CI's push trigger to test the merged result.
- The plugin adds a hook to all your Claude sessions. It blocks `git reset --hard`, `gh pr merge --admin`, merging `main` into a branch, and force pushes to `main` or `night/*`.

## Next

A bench that runs night-flow and Matt Pocock's `implement-spec` on the same tickets, scored by hidden tests, is in [bench/](bench/). Other ideas are in [issues](https://github.com/borysusov/agent-flows/issues). Changes per version: [CHANGELOG.md](CHANGELOG.md).
