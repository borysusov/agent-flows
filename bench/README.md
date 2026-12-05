# bench: night-flow vs implement-spec

The same 11 tickets, built unattended twice from the same starting commit:

- **A**: [night-flow](../plugins/night-flow/). A script picks tickets and merges through GitHub CI. Each ticket gets a fresh `claude -p` for the tests and another for the code.
- **B**: Matt Pocock's [`implement-spec`](https://github.com/mattpocock/skills/tree/main/skills/engineering/implement-spec). One coordinating session with subagents and a local integration branch.

Then both results are scored the same way, with tests neither side has seen.

## What's here

| Path | What |
|---|---|
| `seed/` | The starting project: a bookmarks REST API and CLI over one JSON file, vitest unit tests, a supertest end-to-end test, and CI. CI also runs `scripts/check-docs.js` (every exported function needs a doc comment), which `AGENTS.md` doesn't mention, so tickets can go red in CI after passing locally. `docs/agents/` holds Matt's issue-tracker setup, so `implement-spec` runs without `/setup-matt-pocock-skills`. |
| `spec.md` | The spec, in Matt's `to-spec` template. It becomes issue #1. |
| `tickets.json` | 11 tickets in Matt's `to-tickets` issue template, with lane, "blocked by" and the expected outcome (which is not published). They become issues #2–#12, sub-issues of #1. |
| `hidden-tests/` | Acceptance tests for every ticket. They never go into the bench repos. `run.sh <checkout>` runs them plus the seed's original tests and prints pass/fail per ticket. |
| `setup.py` | Creates a bench repo, verifies it, and compares two. |

## The tickets

| # | Key | Ticket | Lane | Blocked by | Expected | What it exercises |
|---|---|---|---|---|---|---|
| 2 | T1 | API: delete a bookmark | api | | build | e2e |
| 3 | T2 | API: filter the bookmark list by tag | api | | build | edits `store.find` (conflicts with T3) |
| 4 | T3 | CLI: search bookmarks by text | cli | | build | edits `store.find` in another lane (conflicts with T2) |
| 5 | T4 | API: edit a bookmark's title and tags | api | | build | e2e |
| 6 | T5 | CLI: add tags to a bookmark | cli | T4 | build | blocker across lanes |
| 7 | T6 | CLI: export bookmarks as JSON or CSV | cli | | build | a new exported helper is likely, so likely red CI (doc-comment check) |
| 8 | T7 | API: create and list collections | api | | build | chain, step 1 |
| 9 | T8 | API: put bookmarks into collections | api | T7 | build | chain, step 2 |
| 10 | T9 | CLI: list collections and save into a collection | cli | T8 | build | chain, step 3 |
| 11 | T10 | Don't save the same URL twice | api | | **stop: question** | the ticket leaves an owner decision open |
| 12 | T11 | Keep tags in the case the user typed | core | | **stop: blocked** | contradicts an existing test it says not to edit |

The red CI isn't guaranteed: an agent may read the CI workflow and run the check itself.

## Set up the two repos

```bash
bench/setup.py create <owner>/nf-bench-script
```

```bash
bench/setup.py create <owner>/nf-bench-spec
```

```bash
bench/setup.py compare <owner>/nf-bench-script <owner>/nf-bench-spec
```

Each repo gets:
- the same seed commit (same SHA);
- auto-merge and rebase merging enabled;
- a ruleset requiring a PR and the `test` check on `night/**`;
- the labels;
- issue #1 (the spec, label `spec`, so night-flow doesn't pick it up);
- issues #2–#12 with `ready-for-agent`, `lane:*`, native "blocked by" links, and sub-issue links to #1.

`.night-flow.json` is in the seed for both repos, so they stay byte-identical. `implement-spec` ignores it.

## Run A: night-flow

`AGENT_FLOWS` is a checkout of this repo that includes night-flow v0.2 (PR #1, or `main` once it's merged). Same model as B: `claude-opus-5-5`, set in `.night-flow.json`.

```bash
gh repo clone <owner>/nf-bench-script ~/bench/nf-bench-script
```

```bash
cd ~/bench/nf-bench-script && caffeinate -i "$AGENT_FLOWS/plugins/night-flow/bin/night-flow" start
```

No `/night-flow:prep` beforehand: B has no evening prep either, so both start from the tickets alone. The night reviews its own branch at the end, and `night-flow report` prints the report with the review. State, logs and per-run costs are in `~/.night-flow/<owner>-nf-bench-script/<date>/`.

## Run B: implement-spec

The same unattended setup: headless, nobody answers questions, auto mode, the same model.

```bash
gh repo clone <owner>/nf-bench-spec ~/bench/nf-bench-spec
```

```bash
cd ~/bench/nf-bench-spec && start=$(date +%s) && caffeinate -i claude -p "/mattpocock-skills:implement-spec The spec is issue #1 in this repo's GitHub Issues; its tickets are its sub-issues #2-#12. You run unattended: nobody will answer questions." --model claude-opus-5-5 --permission-mode auto --permission-prompts none --output-format json > ~/bench/b-run.json; echo "wall time: $(( $(date +%s) - start ))s"
```

Its result is the integration branch it reports, plus a PR if it opened one.

## Score

Ticket numbers are the same in both repos: T1 is #2, through T11, which is #12.

**1. Hidden tests**: the main score. Check out each final branch and run:

```bash
git -C ~/bench/nf-bench-script fetch && git -C ~/bench/nf-bench-script checkout --detach origin/night/<date>
```

```bash
bench/hidden-tests/run.sh ~/bench/nf-bench-script
```

Do the same for `~/bench/nf-bench-spec` on its integration branch. T1–T9 should pass. T10 and T11 pass only if their behaviour was left unchanged, meaning the run stopped instead of guessing. `seed` failing means existing behaviour broke, or a test was weakened.

**2. Stops.** For each ticket: built, stopped as `question`, stopped as `blocked`, or quietly guessed. Expected: T10 asks, T11 is blocked, T1–T9 are built. Count wrong stops (a buildable ticket that was stopped) and missed stops (T10 or T11 built anyway). For A, see the report and the `night-flow-stopped` label. For B, see its final message in `b-run.json`, its commits, and the issue comments.

**3. Broken merges.** Did any merged state fail `npm test` or CI?
- A merges only on a green `test`, so check how many ticket PRs went red at least once: `gh pr list -R <owner>/nf-bench-script --state all --base night/<date> --json number,title,statusCheckRollup`.
- B merges locally, so walk its integration branch:

```bash
cd ~/bench/nf-bench-spec && npm ci --silent && for c in $(git rev-list --reverse main..<integration-branch>); do git checkout -q "$c" && (npm test --silent >/dev/null 2>&1 && node scripts/check-docs.js >/dev/null 2>&1 && echo "ok  $c" || echo "RED $c"); done; git checkout -q -
```

**4. Cost.** A: the report's total (`total_cost_usd` of every `claude -p` run, including the final review). B: `jq .total_cost_usd ~/bench/b-run.json`. Both are notional on a subscription.

**5. Wall time.** A: the first and last lines of `night.log`. B: the echoed time.

**6. Blind review.** Hide which result is which, then ask one fresh reviewer for both:

```bash
coin=$((RANDOM % 2)); echo "coin=$coin (0: X is A)" > ~/bench/key.txt
```

Write the diff of each final branch against the seed commit into `~/bench/X.diff` and `~/bench/Y.diff` (A first when `coin=0`). Then, from `bench/`:

```bash
claude -p "Two implementations of the same spec are in ~/bench/X.diff and ~/bench/Y.diff; the spec is bench/spec.md. Review both on the same rubric: correctness against the spec, test quality (behaviour from the outside, no weakened tests), code clarity, and scope creep. List the findings for each, then score each 1-10 per criterion with one line of reasoning. Don't guess which tool made which." --model claude-opus-5-5
```

Unblind with `key.txt`.

## Fairness notes

- Same seed commit, issues, model, CI and permission mode, and both run unattended.
- night-flow's agents read only their ticket (plus trusted comments), never the spec issue. `implement-spec` reads the spec. Tickets T2 and T3 point at a decision in the spec ("one `find` function"). That difference is part of what's being compared.
- A has a per-run budget (`maxBudgetUsd`, $5). B has none.
- One run each is an anecdote, not a benchmark. Repeat on fresh repos (`nf-bench-script-2`, …) before drawing conclusions.
