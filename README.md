# agent-flows

Reusable [Claude Code](https://github.com/anthropics/claude-code) workflows, built as an agent lab: each workflow is a plugin you can install, with notes on how it behaved on real runs.

## night-flow

Works through a reviewed queue of GitHub issues unattended, for example overnight.

- A Python script, not a model, decides which ticket runs next ("blocked by" links, `lane:*` labels, a parallel cap), when to rebase, when to merge and when to stop.
- For each ticket, one fresh `claude -p` writes failing acceptance tests from the ticket, and a second one writes the code that makes them pass.
- Each ticket's PR merges into a night branch only when the required CI checks are green.
- At the end, a review agent reviews the whole night branch. In the morning you read the report and merge the night into `main` yourself.

The idea: the rules that must hold at 3am (merge only on green CI, never run unreviewed tickets, never touch `main`) live in code. The model gets narrow tasks, and the script checks what comes back.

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
