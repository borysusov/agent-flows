# night-flow

A Claude Code plugin that works through your GitHub issues overnight.

You pick tonight's tickets in the evening. A deterministic script runs the night:
it decides which ticket goes next, makes the branches, opens the PRs, merges
after CI passes and stops when something goes wrong. Claude only writes the
tests, the code, the fixes and the reviews, one fresh session per step.
In the morning you review one branch and merge it.

## Install

    claude plugin marketplace add borysusov/agent-flows
    claude plugin install night-flow@agent-flows

## Use

In the evening, in Claude, in your repo:

    /night-flow:prep

It reads the open tickets, asks about anything unclear, and agrees tonight's set with you.

Then in a terminal:

    night-flow start

In the morning, in Claude:

    /night-flow:morning

If the night is still running, it says to wait; if it was cut off (a crash, a dead battery), it offers `night-flow start --resume`, which continues it.

## What a night does

- Each ticket gets its own branch and PR into `night/<date>`.
- One agent writes failing tests, another makes them pass, a third reviews.
- The script merges a PR only after its checks pass ([how a PR merges](plugins/night-flow/README.md#how-a-pr-merges)).
- A ticket that can't be done stops, with the reason on the issue. The rest go on.
- Nothing touches `main`. You merge the night branch yourself.

Needs `gh` and `claude` signed in, and a GitHub Actions workflow that runs on pull requests into `night/**` ([CI on night PRs](plugins/night-flow/README.md#how-a-pr-merges)).
Settings and stop rules: [reference](plugins/night-flow/README.md).
