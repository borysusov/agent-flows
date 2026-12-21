# Code checks facts; agents judge meaning

night-flow's script checks only what git and GitHub can prove (a commit exists, the worktree is clean, CI passed on this head, a file changed), and a review agent judges whether a change is right. This replaces the earlier principle "Deterministic", which made the script answer meaning questions too. Pattern rules that guess at meaning broke on each new repo and grew to about 520 of 858 rules, each written after one incident. The flow itself (step order, retries, when to merge) stays fixed code.

## Consequences

- A rule that reads code or text to decide meaning (a regex over test code, a shell parser over agent commands, workflow YAML parsing) is deleted, not rewritten. A new failure gets a fact check or skill text, never a pattern rule.
- Exception kept as a hard fact: any agent change to `.github/workflows/` stops the ticket, because a PR's CI runs as that PR wrote it.
