# agent-flows

Reusable [Claude Code](https://github.com/anthropics/claude-code) workflows, built as an agent lab: each workflow is a plugin you can install, with notes on how it behaved on real runs.

## night-flow

Works through a reviewed queue of GitHub issues unattended, for example overnight, and leaves one night branch for a human to review in the morning.

It's a **deterministic orchestrator with agents inside narrow boxes**. Everything that must hold at 3am with nobody watching is plain code that can't forget a rule. Claude only writes code, one ticket at a time, and the script checks what comes back.

### Who decides what

**Deterministic** means plain code with fixed rules (the script, a hook, GitHub): same input, same result, no model. An **LLM agent** is a fresh `claude -p` run of a model; its role (`tests`, `build`, `fix`, `review`) picks the model in `.night-flow.json`.

| | Decided by | Kind |
|---|---|---|
| Tonight's set, lanes and shared decisions | `/night-flow:prep` in your own Claude session, with you; nothing is labelled without your OK | LLM, with you |
| Which ticket runs next ("blocked by" links, `lane:*` labels, a parallel `cap`, a `deadline`) | the script | deterministic |
| Branches, worktrees, rebase, push, PR | the script | deterministic |
| Whether a ticket's PR may merge | GitHub: a ruleset requires green CI, then auto-merge | deterministic |
| When a ticket or the whole night stops | the script, by fixed rules | deterministic |
| Acceptance tests for a ticket | a test-writer agent (or the implementer, with `testWriter: false`) | LLM agent `tests` |
| The code that makes them pass | a separate implementer agent | LLM agent `build` |
| A few fix tries (`maxFixTries`) on red CI, a failed gate or a rebase conflict | a fix agent, then the script checks each try | LLM agent `fix` |
| Review of the whole night | a review agent; it changes nothing | LLM agent `review` |
| Fixes for the review's findings | a review fix agent, shipped like a ticket on green CI | LLM agent `fix` |
| The morning report and the PR into `main` | `/night-flow:morning` in your session; you merge | LLM, with you |

Every step, and every key in `.night-flow.json`: [plugins/night-flow](plugins/night-flow/#every-step-and-who-does-it).

### How it's built

- **The loop** is one Python script with no dependencies. Every 10 seconds, and at once when a ticket ends, it re-reads the queue from GitHub, picks the tickets that are ready, and starts each one in its own thread and its own git worktree. State, logs and per-run cost go to `~/.night-flow/`, never into the repo.
- **Each agent is a fresh `claude -p`** with a structured answer (`done` / `blocked` / `question`), a dollar cap for that run (`maxBudgetUsd`, so not for the night), and forbidden commands (`git push`, `gh pr merge`, reading issues straight from GitHub). The script reads the answer and decides the next step.
- **Tests come before code from a different agent.** The test writer commits failing acceptance tests from the ticket alone. The implementer must make them pass, and the ticket stops if it changed them.
- **Failures are contained.** A problem with one ticket stops only that ticket, and the tickets it blocks wait. Problems with the whole night (a new unreviewed issue, `claude -p` itself failing) stop new starts.
- **Prompt injection is kept out.** Agents see only comments from people with write access, and a ticket whose text changed after the night started doesn't run.
- **A safety hook** blocks merging `main` into a branch, `git reset --hard`, `--admin` merges and force pushes to protected branches, in every session with the plugin.

An evening skill (`/night-flow:prep`) is the gate: it reads the spec and tickets, grills you on what's open, checks each ticket (atomic, testable, no one-way doors, shared code first) and labels tonight's set and lanes; the night builds only those. A morning skill (`/night-flow:morning`) shows the report and the review.

Setup, how a night runs, when it stops, and known limits: [plugins/night-flow](plugins/night-flow/). Experimental.

## Install

```bash
claude plugin marketplace add borysusov/agent-flows
```

```bash
claude plugin install night-flow@agent-flows
```

## Next

- A bench that runs night-flow and an LLM-coordinated workflow (Matt Pocock's `implement-spec`) on the same tickets in two identical repos, scored by hidden acceptance tests. In progress.
- More ideas are open [issues](https://github.com/borysusov/agent-flows/issues).
