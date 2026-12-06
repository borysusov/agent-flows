# agent-flows

Reusable [Claude Code](https://github.com/anthropics/claude-code) workflows, built as an agent lab: each workflow is a plugin you can install, with notes on how it behaved on real runs.

## night-flow

Works through a reviewed queue of GitHub issues unattended, for example overnight, and leaves one night branch for a human to review in the morning.

It's a **deterministic orchestrator with agents inside narrow boxes**. Everything that must hold at 3am with nobody watching is plain code that can't forget a rule. Claude only writes code, one ticket at a time, and the script checks what comes back.

### Who decides what

| | Decided by |
|---|---|
| Which ticket runs next ("blocked by" links, `lane:*` labels, a parallel cap) | the script |
| Branches, worktrees, rebase, push, PR, merge | the script and GitHub |
| Whether a ticket's PR may merge | GitHub: a ruleset requires green CI, then auto-merge |
| When a ticket or the whole night stops | the script, by fixed rules |
| Acceptance tests for a ticket | a test-writer agent (or the implementer, with `testWriter: false`) |
| The code that makes them pass | a separate implementer agent |
| A few fix tries (`maxFixTries`) on red CI, a failed gate or a rebase conflict | an agent, then the script verifies each try |
| Review of the whole night | a review agent; you merge the night into `main` |

### How it's built

- **The loop** is one Python script with no dependencies. Every 30 seconds it re-reads the queue from GitHub, picks the tickets that are ready, and starts each one in its own thread and its own git worktree. State, logs and per-run cost go to `~/.night-flow/`, never into the repo.
- **Each agent is a fresh `claude -p`** with a structured answer (`done` / `blocked` / `question`), a dollar budget, and forbidden commands (`git push`, `gh pr merge`, reading issues straight from GitHub). The script reads the answer and decides the next step.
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
