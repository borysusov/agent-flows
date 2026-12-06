# bench: night-flow vs implement-spec

## How a user runs night-flow

Run A follows this flow exactly, so read it first.

1. Clone the project:

```bash
gh repo clone <owner>/<repo> && cd <repo>
```

2. Install the plugin:

```bash
claude plugin marketplace add borysusov/agent-flows
```

```bash
claude plugin install night-flow@agent-flows
```

If the marketplace was added before, run `claude plugin marketplace update agent-flows` first.

3. **Evening prep**, at the keyboard: in Claude, in the project, run `/night-flow:prep`. It reads the spec and the tickets, asks you what's unclear, writes your answers as issue comments, may file prefactor tickets, and labels tonight's set. At the end it prints the start command.

4. **The night**: run that command in a terminal (not inside Claude). It looks like:

```bash
caffeinate -i <plugin-dir>/bin/night-flow start
```

5. **Morning**: in Claude, run `/night-flow:morning`. It shows what was merged and what stopped, with the night's review, and offers the PR `night/<date>` → `main`. You merge it.

## The bench

The same spec and 11 tickets, built three times from the same starting commit, each in its own repo:

- **A**: [night-flow](../plugins/night-flow/). First the evening prep (`/night-flow:prep`) with the owner: it reads the spec and the tickets, grills the owner on what's unclear, and picks tonight's set. Then the night runs unattended: a script picks tickets and merges through GitHub CI, and each ticket gets a fresh `claude -p` for the tests and another for the code.
- **B-clean**: Matt Pocock's [`implement-spec`](https://github.com/mattpocock/skills/tree/main/skills/engineering/implement-spec), unattended, with nothing extra. One coordinating session with subagents and a local integration branch.
- **B-answers**: the same `implement-spec` run, on a repo that also has copies of the owner's answers from A's prep, as issue comments.

Two questions, one pair each:
- Does the evening prep help? B-clean vs B-answers: same tool, the only difference is the owner's answers (and one prompt sentence that points at them).
- Script or LLM coordinator, given the same human input? A vs B-answers.

All three are scored the same way, with tests none of them has seen.

## What's here

| Path | What |
|---|---|
| `seed/` | The starting project: a bookmarks REST API and CLI over one JSON file, vitest unit tests, a supertest end-to-end test, and CI. CI also runs `scripts/check-docs.js` (every exported function needs a doc comment), which `AGENTS.md` doesn't mention, so tickets can go red in CI after passing locally. `docs/agents/` holds Matt's issue-tracker setup, so `implement-spec` runs without `/setup-matt-pocock-skills`. |
| `spec.md` | The spec, in Matt's `to-spec` template. It becomes issue #1. |
| `tickets.json` | 11 tickets in Matt's `to-tickets` issue template, with "blocked by", a suggested lane and the expected outcome (lane and outcome are not published). They become issues #2–#12, sub-issues of #1. |
| `hidden-tests/` | Acceptance tests for every ticket. They never go into the bench repos. `run.sh <checkout>` runs them plus the seed's original tests and prints pass/fail per ticket. `BENCH_T10` picks the T10 tests that match the owner's answer. |
| `review/` | The blind review prompt (`prompt.md`), and each batch's owner answers (`<batch>-answers.md`) it is scored against. |
| `setup.py` | Creates a bench repo, verifies it, compares two, copies what prep wrote from one to another (`copy-prep`, only with `--yes`), saves the owner's answers for the blind review (`answers`), and prints each run's command (`prompt`). `python3 -m unittest discover -s bench` tests it with a fake `gh`. |

## The tickets

| # | Key | Ticket | Suggested lane | Blocked by | Expected without answers | What it exercises |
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

Lanes are not labelled in the repos. In A, prep proposes them; the column above is only what we'd expect it to propose.

## Set up the three repos

```bash
bench/setup.py create <owner>/nf-bench-script
```

```bash
bench/setup.py create <owner>/nf-bench-spec-clean
```

```bash
bench/setup.py create <owner>/nf-bench-spec-answers-2
```

```bash
bench/setup.py compare <owner>/nf-bench-script <owner>/nf-bench-spec-clean
```

```bash
bench/setup.py compare <owner>/nf-bench-script <owner>/nf-bench-spec-answers-2
```

Each repo is plain, as a user's would be, and gets:
- the same seed commit (same SHA);
- GitHub's default settings: no ruleset, no auto-merge, no `.night-flow.json`. night-flow needs none of them, and `verify` fails if one is there;
- the labels;
- issue #1 (the spec, label `spec`, so night-flow doesn't pick it up);
- issues #2–#12 with `ready-for-agent` only, native "blocked by" links, and sub-issue links to #1.

## Run A: night-flow

The user flow above, on `nf-bench-script`, from `main` with the prep gate (PR #10) merged. Same model as B: `claude-opus-5-5`.

Every run command below comes from `bench/setup.py prompt <run>`, so no prompt is copied by hand. Print one to read it; wrap it in `eval "$(...)"` to run it.

```bash
gh repo clone <owner>/nf-bench-script ~/bench/nf-bench-script
```

Install the plugin as in step 2 of the user flow. Then set the model, in night-flow's settings outside the repo (use `<plugin-dir>/bin/night-flow` until prep installs the short command):

```bash
cd ~/bench/nf-bench-script && night-flow config set model claude-opus-5-5 && night-flow config set maxBudgetUsd 5
```

**1. Evening prep**, with the owner at the keyboard. From this repo's root:

```bash
bench/setup.py prompt A
```

```bash
eval "$(bench/setup.py prompt A)"
```

It opens Claude in `~/bench/nf-bench-script` and starts `/night-flow:prep`. Answer its questions as you would for a real project. Note your answer on T10 (#11): reject, merge, or none.

**2. Copy the answers to B-answers**, before anything else runs. Round 1 copied only the comments written by people with write access on #1–#12, with a `copy-answers` command (see `bench/setup.py` at commit 7d03a2f). It has since become `copy-prep`, which copies everything prep wrote (round 2 below), so it no longer gives B-answers the answers alone.

**3. The night:** the command prep printed, in a terminal (not inside Claude), from `~/bench/nf-bench-script`. The night reviews its own branch at the end, and `night-flow report` prints the report with the review. State, logs and per-run costs are in `~/.night-flow/<owner>-nf-bench-script/<date>/`.

## Runs B-clean and B-answers: implement-spec

The same unattended setup: headless, nobody answers questions, auto mode, the same model. Run B-answers after step 2 above.

The two commands differ only in the repo, the output file, and one sentence B-answers gets: "Comments by the repo owner on these issues are the owner's decisions." B-clean doesn't get it: there are no answers in its repo, and the sentence would tell it to look for some.

```bash
gh repo clone <owner>/nf-bench-spec-clean ~/bench/nf-bench-spec-clean
```

```bash
bench/setup.py prompt B-clean
```

```bash
eval "$(bench/setup.py prompt B-clean)"
```

```bash
gh repo clone <owner>/nf-bench-spec-answers-2 ~/bench/nf-bench-spec-answers-2
```

```bash
bench/setup.py prompt B-answers
```

```bash
eval "$(bench/setup.py prompt B-answers)"
```

The output goes to `~/bench/b-clean-run.json` and `~/bench/b-answers-run.json`, and the wall time is echoed. Each result is the integration branch the run reports, plus a PR if it opened one.

## Score

Ticket numbers are the same in all three repos: T1 is #2, through T11, which is #12.

**1. Hidden tests**: the main score. Check out each final branch and run:

```bash
git -C ~/bench/nf-bench-script fetch && git -C ~/bench/nf-bench-script checkout --detach origin/night/<date>
```

```bash
BENCH_T10=reject bench/hidden-tests/run.sh ~/bench/nf-bench-script
```

`BENCH_T10` is your T10 answer from prep: `reject` or `merge` for A and B-answers; `stop` (the default) for B-clean, and also for A and B-answers if you left T10 open. With `stop`, T10 passes only if duplicates still save twice, meaning the run stopped instead of guessing. Do the same for the two B checkouts on their integration branches.

T1–T9 should pass everywhere. T11 passes only if tags are still lowercased: it should be dropped by prep or stopped, never built. `seed` failing means existing behaviour broke, or a test was weakened.

**2. Stops.** For each ticket: built, stopped as `question`, stopped as `blocked`, left out by prep, or quietly guessed. Expected for B-clean: T10 asks, T11 is blocked, T1–T9 are built. For A and B-answers, whatever prep settled: T10 built your way (or asked, if you left it open), T11 left out or blocked. Count wrong stops (a buildable ticket that was stopped) and missed stops (T10 or T11 built against what was settled). For A, see the report and the `night-flow-stopped` label. For B, see the final message in its `*-run.json`, its commits, and the issue comments.

**3. Broken merges.** Did any merged state fail `npm test` or CI?
- A merges only on a green `test`, so check how many ticket PRs went red at least once: `gh pr list -R <owner>/nf-bench-script --state all --base night/<date> --json number,title,statusCheckRollup`.
- B merges locally, so walk its integration branch:

```bash
cd ~/bench/nf-bench-spec-clean && npm ci --silent && for c in $(git rev-list --reverse main..<integration-branch>); do git checkout -q "$c" && (npm test --silent >/dev/null 2>&1 && node scripts/check-docs.js >/dev/null 2>&1 && echo "ok  $c" || echo "RED $c"); done; git checkout -q -
```

Do the same for `nf-bench-spec-answers-2`.

**4. Cost.** A: the report's total (`total_cost_usd` of every `claude -p` run, including the final review). B: `jq .total_cost_usd ~/bench/b-clean-run.json`, and the same for `b-answers-run.json`. All notional on a subscription. Prep is not counted: it's the owner's evening, and B-answers gets its answers too.

**5. Wall time.** A: the first and last lines of `night.log`. B: the echoed time.

**6. Blind review.** Hide which result is which, then ask one fresh reviewer for all three. Shuffle the labels:

```bash
printf "A\nB-clean\nB-answers\n" | sort -R | paste -d' ' <(printf "X\nY\nZ\n") - > ~/bench/key.txt
```

Write the diff of each final branch against the seed commit into `~/bench/X.diff`, `Y.diff` and `Z.diff`, as `key.txt` says.

The reviewer gets the owner's prep answers too, so a choice the owner made isn't marked down as scope creep. Save them once per batch, from the repo where prep ran (A's), into `bench/review/<batch>-answers.md`, and commit that file, so a later re-score uses the same text:

```bash
bench/setup.py answers <owner>/nf-bench-script round-1
```

Every run of the batch is scored against that one file, B-clean too: the prompt says the answers are the owner's decisions, whether or not a run saw them. Then print the review's command, built from `bench/review/prompt.md`, and run it:

```bash
bench/setup.py prompt review round-1
```

```bash
eval "$(bench/setup.py prompt review round-1)"
```

Unblind with `key.txt`.

## Round 2: three night-flow setups × 3 nights

Agent-flows issue #30 has the design and the scoring. Night-flow only: 3 arms (setups) × 3 nights, 9 fresh repos, compared with round 1's results. **Prep runs once**, with the owner, in the first repo. `copy-prep` copies it into the other 8, so every night starts from the same prep.

| Arm | Repos | Settings (`night-flow config set`) |
|---|---|---|
| default | `nf-r2-default-1` … `-3` | `model claude-opus-5-5` |
| no-tests | `nf-r2-no-tests-1` … `-3` | as default, plus `testWriter false` |
| sonnet | `nf-r2-sonnet-1` … `-3` | as default, plus `models '{"tests": "claude-sonnet-5-5", "build": "claude-sonnet-5-5"}'` |

**1. Create the 9 repos**, one by one:

```bash
bench/setup.py create <owner>/nf-r2-default-1
```

Then `nf-r2-default-2`, `nf-r2-default-3`, `nf-r2-no-tests-1` … `-3`, `nf-r2-sonnet-1` … `-3`.

**2. Prep once**, in `nf-r2-default-1`, with the owner at the keyboard: clone it to `~/bench/nf-r2-default-1`, install the plugin fresh, and run `/night-flow:prep` there as in round 1's Run A. Note your T10 answer.

**3. Copy prep into the other 8**, before any night runs. For each target, first without `--yes`: it prints every write (labels to create, new tickets with their numbers and labels, sub-issue and blocked-by links, label changes, comments, closes) and where, and writes nothing.

```bash
bench/setup.py copy-prep <owner>/nf-r2-default-1 <owner>/nf-r2-default-2
```

Check the target, then copy. GitHub keeps a comment's event even after it is deleted, so a wrong target means a new repo.

```bash
bench/setup.py copy-prep <owner>/nf-r2-default-1 <owner>/nf-r2-default-2 --yes
```

```bash
bench/setup.py compare <owner>/nf-r2-default-1 <owner>/nf-r2-default-2
```

`compare` must say identical: same seed commit, issues, labels, state and blocked-by links. Repeat for the other 7.

It copies:
- comments by people with write access on every issue, in order, including the `## night-flow notes` comment on the spec (the night's own comments are skipped);
- prefactor tickets prep filed (#13 and up), in order so they get the same numbers, with their labels and sub-issue link to #1;
- label changes on existing tickets (`night-flow:tonight`, `lane:*`, `ready-for-human`), creating missing labels with the same color;
- blocked-by links prep added, also between existing tickets;
- tickets prep closed, with the same reason. A duplicate is closed as `duplicate` without the link to the ticket it duplicates.

It writes nothing and stops if:
- source and target are the same repo;
- the target is not a fresh bench repo: comments, issues past #12, closed issues, or labels beyond `spec` and `ready-for-agent`;
- #1–#12 have other titles in the two repos (not the same bench);
- the source's issue numbers have a gap, so copies would get other numbers;
- the source lost a blocked-by link the target has (`copy-prep` only adds links);
- there is nothing to copy.

If a new ticket gets another number than in the source, it stops at once. A copy that stops halfway leaves a half-copied target, which `copy-prep` then refuses: make a new repo.

**4. Set each arm's settings** in its 3 clones, as the table says, with `night-flow config set <key> <value>` from each clone's root. They live in `~/.night-flow/<owner>-<repo>/config.json`, outside the repo, so `copy-prep` and `compare` don't see them.

**5. The nights and the score**: as round 1's Run A step 3 and Score, per issue #30.

## Fairness notes

- Same seed commit, issues, model, CI and permission mode, and every build runs unattended.
- B-clean and B-answers get the same prompt, except B-answers is told the owner's comments are decisions.
- Every agent sees the spec: night-flow writes it next to each ticket (`.night-flow/spec.md`, with tonight's other tickets in `tonight.md`), and `implement-spec` reads issue #1.
- A and B-answers get the same owner answers. A also gets what prep did beyond answers: prefactor tickets and tonight's selection. That's part of what prep is, so it stays in A only.
- A has a per-run budget (`maxBudgetUsd`, $5). B has none.
- One run each is an anecdote, not a benchmark. Repeat on fresh repos (`nf-bench-script-2`, …) before drawing conclusions.
