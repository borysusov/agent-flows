# night-flow redesign: from 13,500 lines to about 1,700

Status: done. Decided in a grill session (#520), built in 0.12.12 to 0.12.38, the default since 0.13.0, and the old code deleted in 0.13.1 (#534). The text below is the plan as it was, against night-flow 0.12.9 (`fd65b9c`); where it and the [Decisions](#decisions) or the ADRs in `docs/adr/` disagree, those win. Three things came out otherwise: the script is about 3,600 lines, a terminal shows a live screen (#546), and `hooks/guard.py` still blocks a push to the default branch in a prep session, with a short scan in place of the lexer; the agents' hook is `hooks/fence.py`.

## Why

night-flow 0.12.9 is about 13,500 lines of Python in 85 files, plus about 20,000 lines of tests. The skills that tell the agents what to do are about 400 lines. Almost every real-night incident added its own rule, its own stop kind and its own wording: there are 32 stop kinds, a 428-line shell lexer in the guard hook, a 115-line regex for "a test's timeout may go up", a 712-line preflight, and 1,630 lines of terminal and HTML presentation.

Those rules fit the repos the incidents came from. On an unknown repo, each one is a guess about how that repo writes tests, configs and CI. The inventory below counts **858 separate rules**. About 70 check something git or GitHub can prove, and about 265 are plumbing every design needs. The other ~520 judge meaning by pattern matching, handle one past failure, or present one case (by fate: 224 drop, 92 to skill text, 91 covered by the failure rule, 70 by the stop shape, 54 by GitHub's own rules).

The redesign keeps the product (tickets built test-first by agents, reviewed, merged into a night branch through PRs, with one night PR for the owner) and replaces the rules with seven invariants.

## Principles

These replace `plugins/night-flow/PRINCIPLES.md` #1 ("Deterministic") and #4 ("A designed UI"). #2 (zero setup), #3 (prep gives the command), #5 (no pollution), #6 (only through PRs) and #7 (quality over speed) stay as they are.

**P1. The script checks facts; agents judge meaning.** The script verifies only what git and GitHub can prove: a commit exists, the worktree is clean, a check passed on this exact head, GitHub merged it, a file did or didn't change. Whether a change is right, weaker, partial or crosses prep's notes is a review agent's call, guided by skill text. No regex reads code to decide anything.
*Covers:* protected lines and their timeout exception (#101, #134, #135, #506), existing-test line parsing (#437, #452), red flags (#420), stale docs (#259), the CI-log grep that decides test-wrong (#359), the findings `file:line` filter (#320), the build's no-commit special cases (#505).

**P2. One stop shape.** Every agent answers `done`, `question` or `blocked`, with its own words and an optional list of notes for the owner (decisions, by-hand checks, follow-ups, "this is partial"). A stop made by the script is the failing call's own words (git's, GitHub's or claude's). There are no stop kinds, no gap categories and no wording invented per case. The report quotes the words.
*Covers:* the 32 `StopKind`s and their gap texts (`kinds.py`, `report_gaps.py`), `no-tests` / `test-right` / `test-wrong` statuses, "left to the owner" (#512), "unexplained red flag stops" (#420), partial tickets (#251, #320).

**P3. GitHub decides what can merge.** CI, rulesets and required checks are GitHub's. The script waits until every check on the PR's head commit has finished, merges with `gh pr merge --match-head-commit <sha>`, and when GitHub refuses, reports GitHub's reason. It reads `mergeStateStatus` to tell "conflict / behind" (rebase) from "refused" (stop). It never parses rulesets, branch protection or workflow YAML.
*Covers:* `repo_rules.py`, most of `preflight.py` and `repo_facts.py`, the required-checks layering in settings, outside-app check rules (#298, #382), the merge-refusal regexes (#196, #471, #489).
*Kept facts:* no merge until at least one check has reported and no workflow run for that head is still queued or running (#262, #362); a repo without required checks would otherwise merge early.

**P4. One failure rule.** Every outside call (gh, git, claude) goes through one function. A failure is retried with a growing pause (30 s, 1, 2, 5, then every 10 minutes, about an hour in all), honouring a reset time the service gives (usage limit, rate limit). Then it stops only its own ticket. A failure that waiting can't fix, by a fact the tool gives (claude's `api_error_status`, `claude auth status`, `gh`'s exit code 4 or GitHub's 401), stops it at once, and a stalled agent runs once more in a fresh worktree (#555). If the same words, without their ids, stop two tickets in a row, they stop the night (signed out, out of credit); an agent run that used up `maxBudgetUsd` stops only its own ticket (#558). A push that finds its branch moved by someone else stops at once. A write is looked up before it is sent again (a PR, a merge, a comment).
*Covers:* `outage.py` (per-class clocks, "a write counts only once a write goes through"), `landed.py`, the forced-`blocked` retry (#417), usage-limit text parsing, out-of-credit (#241), `gh` signed out, 3-hour stall (#465), the 13 timing constants in `core.py`, end-chore isolation (#467).

**P5. Every agent commit is reviewed before it merges.** The script tracks one fact per branch: commits an agent made since the last approving review. The merge waits for that count to be zero. A CI fix, a rebase agent's conflict resolution or a night fix gets a short review of its own diff. The review is told, as a fact list, which files the test writer committed, which test files that existed before the night changed, and which check-config files changed; whether a change to them is acceptable is the review's judgement. The one exception: any agent change to `.github/workflows/` stops the ticket for the owner, since a PR's CI runs as the PR wrote it.
*Covers:* protected lines and timeouts (#101, #506), "a fix step may not change an existing test" (#321, #437), the workflows ban (#321), test-wrong round trips (#359, #451), the test writer commits only tests (#321), the red-flag stop (#420). This is the one new mechanism; it costs one short review run per post-review fix.

**P6. GitHub holds the state; nothing is undone.** A ticket's progress is its branch and PR on GitHub. A stopped ticket keeps its branch and its PR, as a draft, with the stop words as a comment and the `night-flow:stopped` label. `night-flow start --resume` on a night cut off (no `ended` event in its log) continues it, with tonight's list from its `queued` events: a merged PR is done, a draft one stays stopped, an open one goes back to its CI wait, anything else starts again. The night folder holds only logs (`events.jsonl`, run files) and the report.
*Covers:* `second_try.py`, kept work (#448), `landed` look-ups after Ctrl+C (#504), resume chores and `endDone` (#467, #504), cleanup's undo (closing PRs, deleting branches), `snapshot.json`, `results.json`, `fix.json`, `kept-work.json`, `already-failing.json`.

**P7. Agents are fenced by their environment, not by parsing their commands.** Agents run with no GitHub token (`GH_TOKEN` unset, an empty `GH_CONFIG_DIR`), a push URL that can't push (`GIT_CONFIG_*` env sets `remote.origin.pushurl`), their own `TMPDIR`, `CI=1`, no background tasks, no commit signing, and their process group killed after the run. The script is then the only thing that can push or merge. A 40-line hook blocks only what the environment can't: `git stash` (one stack for every worktree) and `git reset --hard` in a night worktree.
*Covers:* the 428-line `guard.py` lexer (#453, #469), `now.py`, `disallowedTools` prefix lists, the prep-session default-branch push block.

## Rule inventory

The full table, one row per rule (858 rows, with file, lines, origin and fate), is in [Appendix A](#appendix-a-full-rule-inventory). Origins come from `git log -S`, the CHANGELOG and read-only `gh issue view` calls. Its fate column uses: `P1 fact` (kept as a fact check), `P2`–`P4` (covered by that principle; the specific code goes), `skill` (moves to skill text), `plumbing` (needed mechanics, kept but simpler), `drop`. Rows marked `P1 fact` for test-file or workflow checks become P5 in this design (the review gate), since P5 was added after the inventory ran.

The same rules grouped by theme:

| Theme | Files (lines today) | Incidents and issues behind it | Fate |
|---|---|---|---|
| Protected lines, the timeout exception, diff parsing | `git/protected_lines.py` 169, `timeouts.py` 101, `diff_text.py` 63 | #101 (first real night), #134, #135, #373, #506 (real night: night PR stopped over a raised timeout) | P5: the review sees the test writer's files changed and judges. ~15 lines keep the file list |
| Existing tests, test-path rules | `git/existing_lines.py` 84, `which_tests.py` 48 | #321, #437 (real night: chain of 3 tickets lost), #452 (real night: 5 false alarms), #386, #475 | P5. The test-path regex goes |
| Red flags and "an unexplained flag stops" | `git/red_flags.py` 78, parts of `ticket_review.py` | #420 (replay night: `@ts-ignore` plus a rule switched off passed review), #440, #484 | Skill (checklist in ticket-review) + P5 fact list of changed `.github/` and check-config files |
| Stale docs | `git/stale_docs.py` 83 | #259 (replay night), #477 | Skill |
| Test-wrong round trip, test answer | `steps/test_answer.py` 70, parts of `ticket_flow.py`, `merge_flow.py` | #359, #451, #373 | P5: the code agent may change a test with its reason; the review judges. Skill text |
| Test writer verify (only tests, `no-tests`, by-hand skip, seams) | `steps/test_writer.py` 86 | #321, #445 | P1 (did it commit?) + skill. By-hand criteria are skill text |
| Build verify (no-commit done, partial, check record) | `steps/build.py` 102 | #505 (real night), #320, #251 | P2: `done` with its words stands; the review judges |
| Review findings (`file:line` filter, one fix try, read-only, undo rewrites) | `steps/ticket_review.py` 102, `agent/findings.py` 95, `flows/review_flow.py` 270 | #320, #136 | P2 + one generic review → fix loop |
| Night fix "left to the owner", the don't-merge line | `steps/night_fix.py` 50, report code | #512 (real night) | P2: the night review answers `question`; the report puts it first. A finding a fix agent answers it left is named under "Can you merge?" (#553) |
| Half-done rebase, held changes, tidy | `git/half_done.py` 56, `held_changes.py` 26 | #465, #484 | P1: after each agent the worktree must be clean, on its branch, no rebase in progress, else the ticket stops with git's words |
| Guard hook lexer, current-command hook | `hooks/guard.py` 428, `now.py` 31 | #453 (real night: stash shared across tickets), #469 | P7 |
| Agent run: usage limits, forced blocked, budget, credit, stall, leftovers | `agent/agent_run.py` 261, `agent_output.py` 87, `agent_launch.py` 140, `agent_processes.py` 94 | #417, #241, #465, #109 (real night: leftover servers) | P4 + P7; budget cap and process-group kill kept |
| GitHub outage classes, write look-ups, second try, kept work | `github/outage.py` 206, `landed.py` 68, `flows/second_try.py` 91, `folder/kept_work.py` 40, `github/github.py` 206 | #447 (real night: a 3-minute outage cost half of 13 tickets), #448 (real night: cleanup closed green PRs), #454, #463, #290 | P4 + P6 |
| CI wait and merge rules | `flows/ci_wait.py` 533, `merge_flow.py` 265, `github/repo_facts.py` 218 | #59, #112, #178, #196, #262, #362, #380, #471, #489 | P3. Kept: head-sha match, at least one check, no runs going, one re-run of a failed run, rebase on conflict or behind |
| Rulesets and preflight | `github/repo_rules.py` 202, `github/preflight.py` 712 | #222, #262, #298, #322, #381, #382, #473 | P3 + prep skill. Kept: `gh` and `claude` signed in, origin is gh's repo |
| Queue rules | `night/queue_rules.py` 190, `night_queue.py` 332 | #182, #470, #507, solo and lane rules | One ticket at a time: lanes, the cap and solo go. Kept as facts before a ticket starts: open, still labelled, not a spec, no `blockedBy` that is still open and hasn't merged tonight (#552), not assigned elsewhere, no ticket branch whose head night-flow didn't make (#557). Spec-missing becomes the agent's `blocked`; "a new labelled issue stops the night" drops |
| Night open, cleanup, resume | `night/night_open.py` 208, `cleanup.py` 338, `nights.py` 175 | #322, #387, #436 (real night: labels stripped from tickets never run), #467, #504 | P6. Kept: branch + start tag, fetch only our tags, labels touched only on tickets the night ran |
| Issue text | `github/issues.py` 229 | #146, #484 | Kept: trusted comments only (prompt injection), `quiet()` for @-mentions and closing keywords, body cap. "Issue edited after start stops the ticket" drops |
| Stop kinds and gaps | `kinds.py` 250, `stops.py` 87, `night/night_stops.py` 61, `report/report_gaps.py` 176 | many | P2; gap-finding moves to the morning retro skill |
| Settings | `settings.py` 348 | lockfile guessing, 14 dropped keys | Prep skill writes `setup`; 5 keys remain |
| Report and UI | `report/view.py` 525, `board.py` 140, `report_html.py` 361, `report.py` 315, `end_report.py` 123, `night_pr_body.py` 137, `folder/timeline.py` 62, `night_log.py` 170, `follow_ups.py` 78 | #110, #484 | One `events.jsonl`, one line per event on the terminal, a 30–60 line `report.md` that is also the night PR body; the morning skill does the rest |
| Basics and folder | `core.py` 379, `process.py` 335, `cli.py` 394, `folder/night_folder.py` 274, `tickets.py` 186 | — | Plumbing, rewritten smaller |
| Brief prose in Python | `agent/brief.py` 97 | — | Moves to a shared skill include |

### Worth keeping as specific code

The inventory agents, reading independently, agreed on these. Each is a fact or a safety fence, and each is small:

- `gh pr merge --match-head-commit <sha>` and `git push --force-with-lease`, only to `ticket/*` and `review-fix/*` (#146, #440, #479, #487).
- No merge before at least one check reported and while a workflow run on that head is still running (#262, #362).
- One re-run of a failed Actions run before a CI fix (#380), and rebase on conflict or behind, read from `mergeStateStatus` (#196, #471).
- Trusted comments only in the ticket handoff; `quiet()` on agent text in PR bodies (#484).
- Look before re-sending `gh pr create` and before re-merging (#454, #504).
- Record the merge before any later GitHub write (#476).
- Fetch only the night's own tags (#387). Free a branch held by an old night's clean worktree (#436). Worktrees only inside the night folder.
- Agent environment: `CI=1`, no background tasks, 30-minute Bash timeout, no signing, the worktree's own venv, own `TMPDIR`, envFiles only when named and git-ignored (#109, #116, #223, #417, #419, #464).
- Labels touched only on tickets the night ran (#436).

## Target architecture

### The seam

Everything outside night-flow is one module, **Outside**, with one function:

```python
call(tool, args, *, check=False, look=None, cwd=None, input=None, env=None) -> str
# tool: "gh" | "git" | "claude". Raises Stop(words) after P4's retries.
# check: the failure is the call's answer (a conflict, a refusal): Stop at once, no retry.
# look, for a write: before a retry, look() gives what the first try gave if it landed, else None.
```

Two adapters sit behind it: the real one (subprocess, process groups, timeouts, the backoff) and the tests' fake (FakeWorld for `gh`, a real bare repo for `git`, FakeTeam for `claude`). Two adapters make this a real seam. Every other module is written against `call()` and is testable through it, which is why the whole-night tests can stay as the safety net.

### Modules

| Module | Owns | Interface | Lines |
|---|---|---|---|
| `outside.py` | P4: every gh, git, claude call; backoff; reset times; "same words twice stops the night"; process groups; Ctrl+C | `call()` above; `Stop(words)`; `NightStop(words)` | 150 |
| `own_git.py` | The settings that make the script's own git calls ignore the owner's hooks, diff tools and config (#554) | `own(once, args, how)`, `with_settings(env, settings)` | 50 |
| `config.py` | The one settings file: `model`, `maxBudgetUsd`, `maxFixTries`, `setup`, `envFiles` | `load(repo) -> Config`; `set(key, value)` | 50 |
| `github.py` | Every GitHub read and write as a domain verb | `queue()`, `ticket_text(n)` (trusted comments), `find_or_open_pr()`, `pr_state(pr)` (checks, runs going, `mergeStateStatus`, merged), `failed_logs()`, `rerun()`, `merge(pr, sha)`, `comment()`, `label()`, `night_pr(body)` | 230 |
| `repo.py` | Git: worktrees, setup, push, rebase, facts | `open_worktree(branch, base)`, `run_setup()`, `push(branch)`, `rebase(onto) -> clean/conflict`, `is_clean()`, `agent_commits_since(sha)`, `changed_files(a, b)` | 170 |
| `agent.py` | One agent run, P7's environment, budget, answer | `run(step, worktree, files) -> Answer(status, words, notes, cost)` | 170 |
| `steps.py` | Which skill each step uses and which handoff files it reads: a table, no logic | `STEPS = {"tests": ..., "code": ..., "review": ..., "fix": ..., "ci-fix": ..., "rebase": ..., "night-review": ...}` | 60 |
| `change.py` | P3 + P5: one branch from its review to merged. Review → fix loop; push; PR; CI wait; re-run; CI fix; rebase; delta reviews; merge | `land(change) -> Merged | Stop(words)` | 280 |
| `ticket.py` | A ticket's own steps before `land()`: worktree, handoff files, test agent, code agent | `build(ticket) -> Merged | Stop(words)` | 140 |
| `night.py` | Open (branch, start tag, queue), one ticket at a time in queue order, the end (night review → night fix through `land()`, night PR, its CI fixes through `land()`), labels, resume from GitHub | `start(resume)`, `review()` | 250 |
| `lock.py` | One command that changes things runs per repo at a time, by a file lock the operating system holds (#556) | `held(folder, repo)`, `name(folder, night_id)`, `running(folder, night_id)` | 65 |
| `events.py` | `events.jsonl`: append, read, a ticket's last state; one terminal line per event | `log(ticket, ev, **facts)`, `read(night)` | 60 |
| `report.py` | `report.md` from events: can I merge, one line per ticket with its words and notes, not started, cost; the same text quieted and capped as the night PR body | `write(night) -> str` | 90 |
| `cli.py` | `start [--resume]`, `review`, `report`, `config`, `setup`, caffeinate, SIGHUP | `main(argv)` | 100 |
| `hooks/guard.py` | P7's leftovers: `git stash` (not `list`/`show`), `git reset --hard` in a night worktree | Claude Code hook | 40 |
| **Total** | | | **~1,790** |

The target was 1,000–2,000. With one ticket at a time (no lanes, cap or scheduler) the total drops below the ~1,790 above, to about 1,600. The night review and the night PR's CI fixes stay.

### A ticket's way, in full

1. Open a worktree on `ticket/<n>` from the night branch, write the handoff files, run `setup`.
2. Test agent. Not `done` → stop with its words. Record the files it committed (P5's fact list). If it committed nothing, the code agent writes the tests (skill text says how).
3. Code agent. Not `done` → stop with its words. It may change a test-writer test and say why in its notes; nothing stops it.
4. Fact: the worktree is clean, on its branch, with no rebase in progress (P1).
5. `land()`: review agent over the full diff, the ticket, prep's notes and the fact list. Findings → fix agent → review again, up to `maxFixTries`. `question` / `blocked` → stop.
6. Push, open the PR, wait for CI. Red: re-run a failed run once, then a CI fix agent with the logs; its commits get a delta review (P5); push again. Conflict or behind: the script rebases; a conflict goes to a rebase agent, whose commit gets a delta review.
7. Merge with `--match-head-commit`. GitHub refuses for a rule → stop with GitHub's words.
8. Log `merged`. The issue stays open; the night PR body says `Closes #n` for each merged ticket whose notes don't say partial, so GitHub closes it when the owner merges the night PR (P3).

The night review and night fix take the same path from step 5, on a `review-fix/` branch. A red night PR gets CI fix changes through `land()` too. night-flow never merges the night PR.

### What moves into the skills

- `ticket-review`: the red-flag checklist (loosened config, disable comments, skipped or deleted tests, raised timeouts), "a change to the test writer's files needs a reason you accept", stale-docs grep, partial work, prep's notes. Answer `question` when it leaves a decision to the owner.
- A new short `delta-review` mode of `ticket-review`: review only these commits, for the same checklist.
- `tests`: by-hand criteria get no test; commit only tests; `done` with no tests when nothing can be tested, saying why.
- `ticket`: a test that contradicts the ticket may be fixed with its reason in the notes; partial work is said in the notes; seams.
- `ci-fix`: a check already red on the night branch is not this branch's; answer `blocked` with that.
- `prep`: what `preflight` checked (CI covers PRs into `night/**`, rulesets that block the night, a red default branch, a battery) becomes prep's checklist; prep writes `setup` into the config instead of lockfile guessing.
- `morning`: gaps, follow-up filing, the HTML page if wanted, cost history, all from `events.jsonl` and the run files.
- `brief.py`'s night rules prose becomes one shared include the skills read.

## What we lose

| Behaviour that goes | Why it's acceptable, or what replaces it |
|---|---|
| A hard, script-checked guarantee that the code agent didn't touch the test writer's lines | P5: a review agent must accept every change to those files, and the review sees them as a fact list. Risk: a review approves a weakened test (#420 shape). The checklist names the patterns. Open question 2 offers a hard freeze instead |
| The 115-line timeout exception | The review judges a raised timeout like any other test change (#506 becomes a review call, not a stop) |
| Script-found red flags as a stop | The review's checklist plus the fact list of changed `.github/` and config files |
| Test-wrong as its own round trip with the test writer | The code agent fixes the test with a reason; the review judges. One fewer agent run per dispute; the test writer's view is lost |
| Partial tickets merging with "Part of #n" | Still possible: the code agent says partial in its notes, the ticket merges, and the night PR says "Part of #n" instead of `Closes #n` |
| Issues closed at ticket merge | Closed by GitHub when the owner merges the night PR. Until then the report lists them. Truer: the code isn't on the default branch before that |
| Stopped tickets cleaned up at the night's end | Their draft PR stays with the stop words. The next night closes it when it starts the ticket again. Safer (#448), and the owner sees the work |
| Second try with its own shared 30-minute wait | Outside stops go back on the queue once. Same effect, no separate clock |
| Kept work across nights | P6: the open PR on GitHub is the kept work |
| Preflight's 30+ checks | Prep's checklist; at night time, P4's "same words twice stops the night" catches the systemic ones (no CI on PRs, a ruleset blocking pushes) after two tickets instead of zero |
| "A new labelled issue stops the night", "the issue edited mid-night stops the ticket", blockedBy and spec checks | Tonight's queue is what was labelled at the start. Prep owns readiness |
| The live board, HTML report, end box, timeline, `cost` command | One plain line per event, `report.md`, and the morning skill (it can render a page). Breaks principle #4 as written |
| `lane:*`, `night-flow:solo`, `night-flow:model-sonnet`, `night-flow:tests-off` labels | One ticket at a time makes lanes and solo moot; a test writer that writes no tests hands them to the code agent, which covers tests-off; model-sonnet only saved money |
| Reading nights made before the rewrite | Their `report.md` is already written and stays. `report` and `review` read only new nights |
| 32 stop kinds and filed gaps | The words, quoted. The morning retro skill finds night-flow's own failures from `events.jsonl` and the run files |

## Tests

Today: about 20,000 lines in 51 files. Most test one rule each (`test_protected_lines.py`, `test_red_flags.py`, `test_test_wrong.py`, `test_preflight.py` at 1,260 lines). Those rules go, so those tests go with them.

**What stays as the safety net:**

- The fakes, adapted to the new seam: `fake_world.py` (GitHub with state over a real bare origin), `fake_faults.py` (outages, writes that land and error, hangs, rate limits), `fake_repo.py`, `fake_team.py`, `fake_launch.py`, `fake_night.py`. About 2,000 lines today; about 1,500 after.
- Whole-night scenarios from `test_whole_night.py` (59 tests) and the flow-level ones in `test_night_flow.py` and `test_flow.py` that describe outcomes rather than rules. Kept by name where the outcome is the same: every ticket merges; GitHub lag; transient errors come and go; outages of writes only; a write that lands and errors; a merge that lands and errors; secondary rate limit; a hung merge; a deleted issue; a required check that never reports; red → re-run → fix; strict up-to-date rules; conflict → rebase → merge; a ruleset refusal stops only its ticket; a push a ruleset rejects; Ctrl+C mid-merge; hooks and signing that fail; Latin-1 and binary files; agent text mentions no one and closes nothing.
- New whole-night scenarios for the new invariants: a CI fix that touches a test-writer file gets a delta review before merge; a stopped ticket keeps its draft PR; `start` on a cut-off night continues from GitHub; the same words on two tickets stop the night; an agent can't push (P7).
- A few unit tests where the logic is pure: the backoff schedule, the answer parser, `quiet()`, `report.md` rendering.

Target: about 3,500 test lines, coverage gate unchanged at 90%.

## Migration plan

**Rewrite next to the old code, then switch, then delete.** Not shrinking in place, because:

- Most of the 20,000 test lines assert behaviour that is meant to go. Shrinking in place would rewrite them once per step; a rewrite ports the whole-night scenarios once.
- The old shape (85 modules in 7 layers, 32 stop kinds read back from old nights, `results.json` / `night.log` formats) holds every rule in place. Each in-place step would carry that weight and its back-compat.
- The old night-flow stays the shipped default until the new one passes the same whole-night scenarios, a smoke night and a fresh-user review. Rolling back is one flag.

The new code lives in `plugins/night-flow/bin/nf/`, beside `bin/nightflow/`. Every PR bumps the patch version and stays green.

| PR | What | Ships as |
|---|---|---|
| 0 | `PRINCIPLES.md` rewritten (P1–P7 plus the kept #2, #3, #5, #6, #7), `GLOSSARY.md` trimmed. Docs only | 0.12.x |
| 1 | `outside.py`, `config.py`, `events.py`, the fakes adapted to `call()`; unit tests | unused code |
| 2 | `github.py`, `repo.py`, `agent.py`, the new guard hook (used only by new-code runs) | unused code |
| 3 | `change.py`, `ticket.py`; whole-night ticket scenarios ported | unused code |
| 4 | `night.py`, `report.py`, `cli.py` behind an opt-in flag of `night-flow start`; the rest of the whole-night scenarios; skills updated so each reads its handoff files as optional and works for both | opt-in |
| 5 | Release 0.13.0: the new code becomes the default, `--v1` keeps the old one for one release. Fresh-user review and smoke night per AGENTS.md, plus one real night on a sample repo | default |
| 6 | Delete `bin/nightflow/`, its tests, `--v1`, `now.py`; README rewritten | 0.13.1 |

While this runs, the old code takes only fixes for nights that can't finish. PR #518 and similar per-bug rules wait for the rewrite.

## Decisions

Settled in the grill session on #520. The owner accepted every recommendation.

1. **Rewrite, not shrink in place.** New code beside the old; switch when it passes the same whole-night scenarios; then delete the old code.
2. **Code checks facts; agents judge meaning** ([ADR 0001](adr/0001-code-checks-facts-agents-judge-meaning.md)). Replaces principle #1 "Deterministic". The flow itself stays fixed code.
3. **No live board, no HTML report.** One plain line per event, `report.md`, and the morning skill. Replaces principle #4.
4. **Test-writer tests: a review gate** ([ADR 0003](adr/0003-review-gate-for-test-writer-tests.md)), not a hard freeze.
5. **One ticket at a time** ([ADR 0002](adr/0002-one-ticket-at-a-time.md)). Lanes, `--cap`, solo, parking and second tries go. The queue is by number, but a blocker runs before the tickets it blocks (#552).
6. **Finished work lives on GitHub.** Issues close through `Closes #n` when the owner merges the night PR; a stopped ticket keeps its draft PR and branch until the owner puts `night-flow:tonight` back on it. The next night then starts it from scratch: it says on the old PR which night replaces it, closes it and replaces the branch, but never a branch whose head no night on this computer made (#557). So a blocker counts as done when its issue is closed or its ticket has merged into tonight's branch (#552).
7. **Workflow files.** Any agent change to `.github/workflows/` stops the ticket; no review can approve it.
8. **Start checks: five facts.** gh and claude signed in, origin is gh's repo, the default branch isn't already red, the night's labels exist. Advice moves into prep's text.
9. **Labels.** Only the night's own labels stay; `lane:*`, solo, tests-off and model-sonnet go.
10. **The end-of-night steps stay**: night review, night fix and CI fixes on the night PR, each through `land()`.
11. **Old nights.** `report` and `review` read only nights made by the new code.
12. **Version.** The switch ships as 0.13.0; 1.0.0 after a real night on it goes well.
13. **No assigning.** Issues aren't assigned to the signed-in user while their ticket runs (#558). The night's label and the lock already say what runs, one ticket at a time, and assigning would add writes to each ticket and an undo for a night cut off. An issue assigned to someone else still doesn't start.

---

## Appendix A: full rule inventory

Four read-only inventories, one per layer, made against 0.12.9. Origin key: **RN** real night, **RP** replay night on a real repo, **SN** smoke night, **AU** code or principles audit, **FU** fresh-user release review, **D** design idea. Fates use the starting principles P1–P4 (see the note under [Rule inventory](#rule-inventory)).


### A.1 github/ and night/


#### github/github.py (206)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Every gh call goes through one transport (`gh`, `json`, `try_gh`) | github.py | 53-84,122-165 | 0.1 | plumbing | One choke point for P4 |
| A rate limit is waited out until its reset +5 s, up to LIMIT_WAITS=5 times per call | github.py | 81-84,105-121,167-177 | #58 (0.4.x) | P4 | Retry with backoff |
| A rate limit that resets "too late" stops the whole night (NightStop GITHUB) | github.py | 110-116 | #58 | P4 | Should stop only its ticket; or simply wait |
| A secondary rate limit waits for Retry-After, at least SECONDARY_WAIT=60 s | github.py | 167-177 | #483 (0.11.8) | P4 | Same backoff |
| The rate-limit reset is read from `gh api rate_limit` (graphql vs core bucket) | github.py | 193-206 | #58 | P4 | Fixed backoff is enough |
| Network error or 5xx: GH_TRIES=3 tries, but only when `safe_to_repeat` | github.py | 57-71 | #237 (0.7.20) | P4 | Retry; idempotency handled once (see landed) |
| A TRANSIENT error ("Something went wrong", 5xx) goes into the outage wait | github.py | 76-80 | #447 (0.11.9), incident: 3-min GraphQL outage cost half a 13-ticket night | P4 | Same backoff, longer cap |
| A REST read retries only once `gh api rate_limit` answers (a probe); other calls retry after each pause | github.py | 86-95 | #454, #468 | drop | A probe class split; plain retry is enough |
| Before resending a write, a look at GitHub checks whether it already went through | github.py | 92,100-103 | #454 | plumbing | Avoid duplicate PRs and merges; keep for pr create/merge only |
| A write not safe to repeat, with no way to look, fails unsent after one wait | github.py | 96-99 | #454 | P4 | Fails its ticket |
| Ctrl+C: no gh call waits (rate limit or outage) | github.py | 50,111-112 | #481, incident risk: Ctrl+C hangs up to 1 h | plumbing | Stop must be prompt |
| `try_gh` never raises: logs the error and returns "" | github.py | 158-164 | early | plumbing | Best-effort writes (labels, comments) |
| `down()`: while any call waits for GitHub, the queue starts no new ticket | github.py | 144-146 | #447 | drop | P4: each ticket retries on its own |
| `waits_at_most`: one shared outage budget for a pass of second tries | github.py | 148-151 | #463 (0.11.16) | drop | Second tries go |
| `waited()`: seconds spent waiting for GitHub are left out of the CI-wait timeout | github.py | 153-156 | #447 | drop | Simple wall-clock CI timeout |

#### github/outage.py (206)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| GitHub down: pauses of 30,60,120,300,600 s, then the last one again, up to OUTAGE_LIMIT=1 h | outage.py | 174-189; core | #447, incident (above) | P4 | This is the backoff; keep only the numbers |
| A call's class is READ vs WRITE: an outage may hit writes only | outage.py | 16,38-50 | #454 | drop | Class split goes |
| REST vs GraphQL classes: REST answering says nothing about GraphQL | outage.py | 17-24 | #468 | drop | Class split goes |
| Each call keeps its own clock and its own growing pauses | outage.py | 38-50 | #468 | drop | Per-call backoff is just a loop |
| A call that fails for 15 min (OUTAGE_OWN) while others of its class succeed is its own error, not an outage | outage.py | 127-128,184,197-201 | #468, "wait can loop forever" | drop | One cap per call is enough |
| Once one call waited the full hour, later calls of that class fail at once until one succeeds (`given_up`) | outage.py | 64,107,125-126,146-148 | #447 | drop | Ticket-local failure |
| One log note per outage, quoting githubstatus.com | outage.py | 14,27-35,129-136,153-160 | #447 | drop | Log the error text; nice-to-have only |
| A GitHubDown that outlasts the limit stops only that call's ticket | outage.py | 204-206 | #447 | P4 | It is P4 exactly |
| Budget-ran-out error with its own text | outage.py | 141-145 | #463 | drop | Second tries go |
| Night stopping: no wait, raise at once | outage.py | 123-124,139-140,192-194 | #481 | plumbing | Merge into the transport loop |
| `answered()`: a success of a class clears given_up and marks waiters | outage.py | 102-112 | #468 | drop | Class split goes |
| Thread-local count of seconds waited | outage.py | 65,90-100 | #447 | drop | See `waited()` |

#### github/landed.py (68)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Which gh args are writes (the WRITES subcommands; `gh api` with -X or field flags) | landed.py | 6-24 | #454 | plumbing | Needed only if writes keep "look before resend" |
| pr create: an open PR from `--head` already exists, so return its URL | landed.py | 33-34,46-51 | #454 | plumbing | A duplicate-PR guard is worth keeping |
| pr merge: state MERGED means it went through | landed.py | 35-36 | #454 | P1 fact | Merge happened is a fact |
| issue comment: a comment with the same body exists | landed.py | 37-38,59-62 | #454 | drop | A duplicate comment is harmless |
| issue close: state CLOSED | landed.py | 39-40 | #454 | drop | Close is idempotent |
| edit --add-label: the label is already there | landed.py | 41-42,65-68 | #454 | drop | Label add is idempotent |

#### github/issues.py (229)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Only comments from OWNER/MEMBER/COLLABORATOR reach the agent's prompt | issues.py | 13-16; core TRUSTED | a9eda82 (0.4.x) | P1 fact | Prompt-injection guard on public repos; GitHub proves authorAssociation |
| Body hash recorded so a mid-night issue edit can be detected | issues.py | 9-10 | a9eda82, #146 | P1 fact | Cheap fact; the stop decision could move to review |
| Prep's notes comments go to notes.md, not into the ticket text | issues.py | 19-30 | 0.12.x notes | plumbing | Prompt shaping |
| Acceptance criteria: checkbox items plus list items under an "Acceptance criteria" heading | issues.py | 33-56 | 0.4.7 | skill | Agent/reviewer reads criteria |
| A ticket with every criterion "by hand"/"manual" is the only one that may have no test | issues.py | 59-63 | 0.4.7 | skill | Judgement belongs to the test writer and review |
| By-hand checks: the command in backticks, else the one `Allowed check:` line | issues.py | 67,80-99 | #440 (0.11.7) | skill | Night PR checklist written by an agent |
| `Owner check:` lines from the latest ticket notes join the owner checklist | issues.py | 68-70,96-115 | #450 (0.11.12) | skill | Same |
| Criteria matched across tags and case (`same_check`) | issues.py | 71,118-124 | #450 | drop | Goes with the above |
| Spec = GitHub parent, else a `## Parent #N` line | issues.py | 127-132 | 0.4.x | plumbing | Context for the agent |
| A missing spec issue has its own stop text | issues.py | 135-138 | #507 (0.12.3), incident: raw GraphQL error filed as a GitHub outage | P2 | Agent says blocked in its own words |
| Agents see tonight's sibling tickets with lanes ("build only your own") | issues.py | 141-154 | 35fd115 | plumbing | Prompt context |
| Everything posted is signed with the attribution line, never twice, and adds "— night-flow" | issues.py | 157-166 | #119 (0.4.31), #263 | plumbing | Tiny, keep |
| Agent text in a PR body: @mentions put in backticks, closing keywords broken ("Fixes issue #9"), code spans kept | issues.py | 169-199 | #484 L7 (0.11.8) | plumbing | Cheap safety: no stray pings, no wrong issue closes |
| Ticket PR body: "Closes #n", or "Part of #n" with closing keywords removed for a partial ticket | issues.py | 202-210 | #251 (0.7.16), incident: replay night closed an issue meant to stay open | plumbing | "Partial" is the agent's word (P2); the script only formats it |
| PR body lists existing tests changed ("the test writer's own lines are unchanged") | issues.py | 211-215 | 0.9.x | P1 fact | A fact about files |
| PR body names images kept in the night folder | issues.py | 216-218 | 0.10.x | drop | Report detail |
| Merged comment; a partial ticket's issue stays open, with the agent's reason | issues.py | 223-229 | #251 | plumbing | Format only |

#### github/repo_facts.py (218)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| GitHub lists are read page by page, 100 per page, at most 10 pages | repo_facts.py | 28-42 | 1077a2c (0.10.x) | plumbing | Needed for any list |
| Only workflows that are files under .github/workflows count as CI (not Dependabot/Pages/Copilot) | repo_facts.py | 45-57 | #180 (0.4.37) | P3 | The required checks decide what CI is |
| The CI wait holds while a run for the head SHA is queued/in_progress/pending/requested, but not "waiting" (an env approval) | repo_facts.py | 22-25,60-64 | #362 (0.10.5), risk: a PR merges before a needs:-gated job shows; c0e1bb3: a deploy approval held merges | P3 | GitHub's required checks gate this; **risky without a ruleset** |
| Required checks come from rulesets on the base | repo_facts.py | 67-80 | #112 (0.4.27) | P3 | gh pr merge refuses without them |
| Required checks come from classic protection too; 403/404 = none | repo_facts.py | 83-100 | #106 (0.4.10) | P3 | Same |
| Which app ran each check (Actions slug or "status") | repo_facts.py | 103-116 | #298 (0.9.15) | drop | Only feeds outside_actions |
| Allowed merge methods from the repo settings, in rebase/squash/merge order; none read = all | repo_facts.py | 119-130 | 77b6504 | plumbing | gh pr merge needs one method |
| A method GitHub refuses is dropped for every ticket (shared, locked), and the next one is tried | repo_facts.py | 133-161 | 0.4.24, #472 | P3 | Read the allowed method once; report the refusal |
| Rollup buckets: SUCCESS/NEUTRAL/SKIPPED pass, CANCELLED cancel, STALE pending, other conclusions fail; status ERROR/FAILURE fail | repo_facts.py | 164-174,201-218 | 6f20722, 0.10.2 | P1 fact | "CI green" is the core fact; keep the mapping small |
| Actions vs outside-app check detection (workflowName or /actions/runs/ link) | repo_facts.py | 209-212 | #298 | drop | Not needed if GitHub gates |
| CI in a word (red / CI running / green / no CI) for kept work and the report | repo_facts.py | 186-193 | 0.11.7 | plumbing | Report text |

#### github/repo_rules.py (202)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| A night-branch ruleset that requires an approving review stops the night | repo_rules.py | 68-69 | #112 | P3 | GitHub refuses the merge; risky only for cost (every ticket builds first) |
| required_signatures on the night branch stops unless the merge method is squash | repo_rules.py | 70-74 | #472 (0.11.15) | P3 | GitHub refuses; report it |
| A strict "up to date before merging" rule only warns (slower night) | repo_rules.py | 20-24,75-76 | #471 (0.11.15) | P3 | Rebase-on-behind is plumbing elsewhere |
| creation/update rules on the night branch or the start tag stop the night | repo_rules.py | 28-30,77-78,90-93 | #112 | P3 | The atomic push fails and says so |
| creation/update/required_signatures on ticket/** or review-fix/** stop the night | repo_rules.py | 31-37,81-87 | #472, agents' unsigned commits | P3 | The push fails and the ticket stops |
| non_fast_forward on ticket branches warns: a ticket that rebases stops | repo_rules.py | 25-27,84-85 | #472 | P3 | Push refusal reported |
| Rulesets the user may always bypass or is exempt from are skipped; only active branch/tag ones count | repo_rules.py | 113-117 | #112 | P3 | Goes with the file |
| A ruleset or rule GitHub won't show (403/404) is ignored | repo_rules.py | 38,96-103 | #112 | P4 | No stop from a GitHub error |
| GitHub ref glob: `*` stops at a slash, `**` doesn't; ~ALL and ~DEFAULT_BRANCH | repo_rules.py | 41-60 | #184 (0.4.41), false stop from classic rule `*` | drop | Goes with the file |
| Ticket and review-fix lines merged when the same | repo_rules.py | 124-142 | #472 | drop | Text detail |
| Classic protection matching the night branch: review or push restriction stops; strict checks warn | repo_rules.py | 158-202 | #471 (0.11.15) | P3 | GitHub refuses; report it |

#### github/preflight.py (712)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| claude -p not signed in stops the night | preflight.py | 28-33,299-303 | #112 | plumbing | A cheap machine fact; nothing works without it |
| gh older than 2.94.0 stops (needs the blockedBy/parent/subIssuesSummary fields) | preflight.py | 24,110-119,304-309 | #112, 0.10.x | plumbing | Hard dependency |
| gh not signed in stops, and nothing else is asked of GitHub | preflight.py | 260,310-314,529-530 | #112 | plumbing | Hard dependency |
| Default branch's latest-commit CI: failed jobs of completed, non-passing runs (an older commit's red run doesn't count) | preflight.py | 36-89 | #254 (0.7.17), #381 | P1 fact | "What is red before tonight" is a fact |
| Red commit statuses on the default branch count as known failures | preflight.py | 54-58,92-99 | #322, #298 | P1 fact | Fold into one rollup read |
| Outside apps' failed check runs on the default branch | preflight.py | 407-417 | #381 | drop | Rollup covers it |
| Known failures are listed for every agent ("Checks failing on main before tonight") | preflight.py | 102-107 | #254 | P1 fact | Fact handed to agents |
| A gating check red on the default branch stops the night (cancelled doesn't count) | preflight.py | 387-404 | #381 (0.10.16), risk: every ticket pays ~3 agent runs and then stops | P1 fact | **Keep**: a cheap fact that saves a wasted night |
| A GitHub error never produces a preflight stop (read_default_ci_or_none) | preflight.py | 589-595 | #381 | P4 | — |
| YAML-ish parse of `on:` triggers: inline, list, nested block, branches/branches-ignore, negation, tags-only push | preflight.py | 122-181 | #222, #238, #291 | drop | P3: let GitHub show which checks run |
| A workflow counts as CI if pull_request covers night/** or push covers ticket/** | preflight.py | 184-197 | #238 (0.7.3), #222 (0.6.6) | P3 | Requires checks on night/**; **risky** (#222: every ticket stops waiting for checks that never come) |
| No CI on night PRs (and no requiredChecks) stops the night: "merges only what CI checked" | preflight.py | 420-431,490-504 | #262 (0.7.8), #222 | P1 fact | **Keep simplified**: the first PR with zero checks, or zero required checks, is a fact |
| A workflow that runs only for some `paths:` warns | preflight.py | 200-221 | #293 (0.9.10) | drop | GitHub shows no check; the CI wait times out |
| A workflow whose branch filter skips night PRs warns while another counts | preflight.py | 471-482 | #498 (0.12.1) | drop | — |
| The suggested edit to a workflow's branch filter | preflight.py | 434-457,485-487 | #291 (0.9.1) | skill | `check` skill can explain the fix |
| A `types:` filter with only closed/labeled doesn't check code | preflight.py | 460-468 | #498 | drop | — |
| Workflow files git can't show: count the API's workflows instead | preflight.py | 224-236 | #498 | drop | — |
| A required check not run by Actions and not in requiredChecks warns, with the config command (it includes every non-Actions check) | preflight.py | 363-384 | #298 (0.9.15), #382 (0.10.16), risk: red code could merge | P3 | Require it on night/** so GitHub refuses |
| origin isn't gh's default repo stops the night (fork case); renamed repos are resolved through GitHub | preflight.py | 317-360 | #473 (0.11.15), PRs opened for branches the repo lacks | P1 fact | **Keep**: a cheap fact; otherwise every PR fails |
| No origin remote stops the night | preflight.py | 330-337 | #473 | plumbing | — |
| Queued issues assigned to someone else warn | preflight.py | 239-246,569-586 | #182 (0.4.38) | drop | The queue's not_ready says it |
| No caffeinate, or not a Mac: "nothing keeps the machine awake" warns | preflight.py | 249-257 | 0.1 | skill | README/prep |
| A Mac with a battery: keep the lid open (advice, not a report gap) | preflight.py | 635-650 | #185 (0.4.42), #227 | skill | README/prep |
| ANTHROPIC_API_KEY set warns (it bills the API) | preflight.py | 626-627 | 0.1 | skill | — |
| The short `night-flow` command isn't installed or isn't on PATH (asks the login shell) | preflight.py | 263-278 | #206 (0.5.10) | skill | Setup's job |
| Token advice: use CLAUDE_CODE_OAUTH_TOKEN for long nights | preflight.py | 281-292 | #206 | skill | — |
| Rebase merging is off warns ("merge with squash") | preflight.py | 549-550 | 77b6504 | drop | — |
| Earlier night branches not on the default branch yet warn (PR merged or ancestor) | preflight.py | 653-712 | #120 (0.4.30) | skill | Morning skill's job |
| With no stop, the stop label and the tonight label are created (colors, descriptions) | preflight.py | 563-564,598-620 | #112, #228 | plumbing | Labels must exist |
| `git fetch origin` before reading workflow files | preflight.py | 534 | #112 | plumbing | — |
| Preflight shared by `check` and `start`: stops exit, warnings print, machine lines | preflight.py | 509-566 | #205 (0.5.8), #206 | plumbing | Shrinks to ~5 checks |

#### night/cleanup.py (338)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Tickets left in flight by an earlier start are rerun from scratch: PR closed, branch and worktree removed, unassigned, record dropped | cleanup.py | 40-75 | 0.4.9 (51bafa8) | plumbing | Resume needs it |
| A cut-off ticket picked up from kept work, or in its second try, keeps its work | cleanup.py | 49-54,206-212 | #482, #447 (0.11.8) | drop | Kept work and second tries go |
| A cut-off ticket whose PR merged meanwhile counts as merged; the issue is closed or commented (partial stays open) | cleanup.py | 55-71 | 0.4.9, #251 | P1 fact | Merge happened is a fact |
| A comment that may have gone through isn't sent twice (safe_to_repeat=False) | cleanup.py | 56-66 | #454 | P4 | — |
| Follow-ups resolved, or dropped, with the ticket | cleanup.py | 68-74 | #320 (0.9.17) | drop | Follow-ups belong to the agent/review |
| Undo closes the PR without --delete-branch (the worktree holds the local branch) | cleanup.py | 84-87 | #179 (0.4.36) | plumbing | — |
| Undo of a merged ticket keeps it assigned but still deletes its branches, so a partial/reopened ticket can rerun | cleanup.py | 77-92 | #385 (0.10.14) | plumbing | The ticket-branch guard needs it |
| A person's commits on the night branch: first-parent commits whose committer isn't GitHub and that aren't in a merged PR (author time + subject) | cleanup.py | 18,94-143 | #146 (0.4.25), #179 false alarm (rebase merges), #247 (replay night false alarm) | drop | A report note with two false-alarm fixes; review can see it in the diff |
| GitHub's cut headline joined back ("…") | cleanup.py | 21-27 | #247 | drop | Goes with the above |
| The review fix's PR may be missing (a stopped fix) | cleanup.py | 101-102 | #434 (0.11.5) crash | drop | — |
| At night end every stopped ticket is undone so the next night redoes it; stopped-by-you stays for --resume | cleanup.py | 145-168 | 0.4.x | plumbing | — |
| A ticket stopped as GitHub-down keeps its open PR and branch for the next night (only its worktree goes) | cleanup.py | 152-153,190-204,214-237 | #448 (0.11.9), incident: cleanup closed 2 green PRs and deleted a reviewed branch | drop | **Risky**: replace with "cleanup never closes a PR or deletes a pushed branch" |
| One ticket that can't be undone doesn't stop the others (#467) | cleanup.py | 155-161 | #467 (0.11.16), incident: transferred issue crashed the end, no report | P4 | — |
| Kept work whose issue is closed or gone is undone; unreadable keeps | cleanup.py | 170-188 | #482 | drop | Kept work goes |
| Night labels removed from every ticket of the snapshot; night-made labels that no open issue uses are deleted | cleanup.py | 239-295 | #228, 0.6.x | plumbing | Simplify: remove from tickets the night touched only |
| A stopped night leaves the tickets it never started labelled | cleanup.py | 247-250 | #436 (0.11.6), incident: labels stripped from untouched tickets, prep's plan restored by hand | plumbing | **Keep**: touch only tickets the night ran |
| A label read failure skips that ticket only | cleanup.py | 251-258 | #467 | P4 | — |
| The old stop label is renamed to the new one, then deleted | cleanup.py | 287-289,297-322 | #228 (0.6.7) | drop | Migration done |
| All worktrees removed at night end except those of tickets stopped by you; `git worktree prune` | cleanup.py | 324-338 | 0.5.x | plumbing | — |

#### night/night.py (278)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Parts built once and wired (NightParts) | night.py | 54-127 | refactors | plumbing | Shrinks a lot |
| SIGINT and SIGHUP both stop the night (closed terminal, dropped SSH) | night.py | 39-41 | #499 (0.12.2), agents left running | plumbing | — |
| A second Ctrl+C or hang-up can't cut the stop short | night.py | 240-255 | #499 | plumbing | — |
| A network error outside any ticket cuts the night off: no end report, resumable | night.py | 178-179,186-198 | #237 (0.7.20) | P4 | — |
| Before the snapshot exists, "start again", not --resume | night.py | 194-197 | #484 L10 | drop | Text detail |
| Any surprise: traceback to night.log, agents stopped, tickets in flight stopped with label, end without review | night.py | 180-181,200-224 | 0.4.x | plumbing | One surprise path (P2 shape) |
| A crash waits up to SETTLE=60 s for ticket threads so no chore runs beside a merge | night.py | 43-45,205 | #484 L11 (0.11.16) | drop | Rare; merge is idempotent via facts |
| If the end itself crashed, the end isn't run again | night.py | 222-223 | #467 | plumbing | — |
| halt: no new agents, stop running ones, kill gh/git process groups | night.py | 226-235 | #464 (0.11.10-13), hangs froze every ticket | plumbing | — |
| Terminal stop cause is BY_YOU or CLOSED (hang-up) on each ticket | night.py | 244 | #504 (0.12.6) | drop | One "stopped by you" |
| A ticket whose merge GitHub made during the stop is recorded merged (LANDED_WAIT) | night.py | 258-262 | #504 | P1 fact | **Keep**: ask GitHub whether the merge happened |
| Stop lines: in-flight tickets with PR, and "review or its fix was running" | night.py | 264-277 | 0.4.x | drop | Report text |
| No auto-merge: the script merges each PR itself once checks pass | night.py | 156 | 77b6504 | P3 | `gh pr merge --auto` would let GitHub decide |
| A night already run by a live night-flow raises NightRunning | night.py | 164 | 0.4.9 | plumbing | — |

#### night/night_open.py (208)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Greeting lines; an earlier start's report is dropped on resume | night_open.py | 49-69 | 0.4.9 | plumbing | — |
| Preflight warnings are logged as CONFIG gaps, except the laptop advice | night_open.py | 79-80 | #227 (0.6.4) | drop | — |
| Classic protection checks on the night branch join the required list | night_open.py | 87-94 | #106 (0.4.10) | P3 | GitHub gates |
| Kept work of tonight's tickets is picked up | night_open.py | 96-101 | #448 | drop | — |
| Fetch branches and only night-start tags, never all tags | night_open.py | 28-36 | #387 (0.10.15), a moved tag crashed the night at fetch | plumbing | **Keep**: one-line fix |
| An existing night branch is reused | night_open.py | 108-111 | 0.4.9 | plumbing | — |
| New night: tag and branch pushed atomically, with --no-verify | night_open.py | 113-126 | #464 (no hooks), 0.9.x atomic | plumbing | — |
| The queue snapshot is written once per night (not on reuse, or if tickets are recorded) | night_open.py | 129-134 | 0.4.x | plumbing | — |
| A missing or unreadable snapshot stops the night | night_open.py | 135-140 | 0.11.x | plumbing | — |
| A night branch without its start tag stops before any ticket | night_open.py | 143-154 | #322 (0.9.16) | P1 fact | Cheap; the review needs a diff base |
| Snapshot holds tickets, body hashes, titles, lanes, spec lines | night_open.py | 156-185 | #507 spec lines | plumbing | — |
| Known failures recorded once at first open; a resumed night doesn't reread | night_open.py | 187-208 | #254, #322 | P1 fact | Simplify |
| GitHub unreadable: nothing recorded, asked again later | night_open.py | 196-204 | #447 | P4 | — |

#### night/night_queue.py (332)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| A ticket with a ticket/<n>-* branch on origin doesn't start | night_queue.py | 44-54 | 0.1 | P1 fact | A branch exists is a fact; prevents double work |
| …except a ticket whose work was kept | night_queue.py | 49 | #448 | drop | — |
| An issue GitHub won't show is "not ready"; the others still start | night_queue.py | 56-66 | #470 (0.11.16), one deleted issue stalled the queue | P4 | Its own failure only |
| A spec line naming a missing issue makes the ticket not ready; looked up once per night; a refused lookup isn't a stop | night_queue.py | 68-82 | #507 (0.12.3), incident | P2 | The agent reports blocked |
| Second tries start ahead of new tickets under the same cap | night_queue.py | 84-92 | #463 (0.11.16) | drop | P4: no second-try machinery |
| The GitHub login is asked once | night_queue.py | 94-98 | 0.4.38 | plumbing | — |
| The loop ends when nothing runs, nothing started and no usage pause | night_queue.py | 100-117 | 0.4.x | plumbing | — |
| GitHub down: no ticket starts until it answers | night_queue.py | 119-128,142 | #447 | drop | P4 per ticket |
| Usage limit: no ticket starts before the reset; the night waits | night_queue.py | 129-132 | 0.4.x | plumbing | Outside call retry (claude) |
| A night stop: nothing more starts | night_queue.py | 123-125 | 0.1 | plumbing | — |
| A queue read failure: retry while tickets run; idle + network: before any ticket cut off (#237), after it the queue ends (#447); GitHub refusal stops the night | night_queue.py | 137-164 | #237, #447 | P4 | One retry rule |
| A rate limit resetting too late stops the night with a report | night_queue.py | 146-147 | #58 | P4 | — |
| Every ISSUE_POLL=300 s: a new issue with the tonight label stops the night; others are noted as "opened during the night" | night_queue.py | 178-205 | #114 (0.4.25) | drop | The snapshot already excludes new tickets; a report note at most |
| The queue is re-read only with a free slot, after a ticket ends, when idle, or every ISSUE_POLL | night_queue.py | 166-172,206-214 | 0.4.x | plumbing | Thrift on calls |
| Why each ticket can't start is recorded for the report | night_queue.py | 216-218 | #227 era | plumbing | — |
| A ready solo ticket waits up to SOLO_WAIT, then the slots drain for it | night_queue.py | 234-241 | #458 (0.11.16), solo always ran last | drop | Simplify the solo rule |
| Any exception in a ticket thread becomes a stop, never silently skipped | night_queue.py | 262-279 | 0.4.x | P2 | One stop shape |
| TicketStop/NetworkError/GitHubError stop the ticket; NightStop and surprises stop the night (naming the ticket) | night_queue.py | 281-293 | #237, #447 | P2 | done/question/blocked per agent; P4 per call |
| A ticket whose PR waits on CI frees its machine slot; merge or stop is recorded without waiting for a slot | night_queue.py | 295-311 | #115 (0.4.24), #246 (0.7.22) | plumbing | Throughput |
| A parked ticket that needs a fix or rebase waits for a slot, ahead of new tickets | night_queue.py | 313-332 | #115 | plumbing | — |
| settle(): wait for ticket threads to end | night_queue.py | 250-259 | #484 L11 | drop | — |

#### night/night_stops.py (61)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| A ticket that has already ended (merged, or stopped by you) refuses a later stop, with a log line | night_stops.py | 31-34 | 0.9.x (first final status wins) | plumbing | — |
| A ticket stop posts a signed comment (not sent twice) and adds the stop label | night_stops.py | 35-48 | 0.4.x | plumbing | — |
| A night stop starts no new ticket and comments on the ticket that caused it | night_stops.py | 50-61 | 0.4.x | P2 | One stop shape |
| `ctrl_c` flag = stopping | night_stops.py | 18-25 | #481 | plumbing | — |
| Terminal stop cause BY_YOU / CLOSED | night_stops.py | 19-21 | #504 | drop | — |

#### night/nights.py (175)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Night id = date, then -2, -3 … the same day | nights.py | 28-52 | 0.4.x (#143) | plumbing | — |
| The latest night, started and without a report, is the resumable one | nights.py | 55-62 | 0.4.9 | plumbing | — |
| Another live night-flow on this night (pid alive and its command says night-flow, no reused pid) blocks a second start | nights.py | 72-94 | 0.4.9 | plumbing | Prevents two runners taking the same tickets |
| `report` first line for a running or cut-off night | nights.py | 97-114 | #225 (0.6.2) | drop | Text |
| A folder stays while unfinished or running; with `reviewed`, until the morning ran | nights.py | 117-129 | #207 | plumbing | — |
| clean keeps only KEPT files; worktrees closed through git | nights.py | 132-149 | #143 | plumbing | — |
| start deletes nights beyond the latest 5 that are clean-able and reviewed | nights.py | 152-166 | #207 (0.5.9) | plumbing | Or drop |
| No night found: exit | nights.py | 169-175 | 0.4.x | plumbing | — |

#### night/queue_rules.py (190)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Lane = the lane:* label; no label = a lane of its own | queue_rules.py | 27-34,76-79 | 0.4.x | plumbing | Prep's parallel plan |
| A solo label holds the whole machine | queue_rules.py | 81-90 | 0.4.x | plumbing | — |
| Not ready: can't be read | queue_rules.py | 101-102 | #470 | P4 | — |
| Not ready: closed | queue_rules.py | 103-104 | 0.1 | P1 fact | — |
| Not ready: no longer labelled tonight (the owner pulled it) | queue_rules.py | 105-106 | 0.1 | P1 fact | Owner's lever |
| Not ready: a spec (spec label or sub-issues) | queue_rules.py | 92-94,107-108 | e84d450 | P1 fact | GitHub proves sub-issues |
| Not ready: the spec line names a missing issue | queue_rules.py | 109-110 | #507 | P2 | Agent says blocked |
| Not ready: assigned to someone other than me | queue_rules.py | 111-112 | #182 (0.4.38) | P1 fact | Team safety |
| Not ready: a ticket branch exists from an earlier run | queue_rules.py | 113-114 | 0.1, #385 | P1 fact | — |
| Not ready: an open issue blocks it (blockedBy) | queue_rules.py | 115-116 | 0.4.x | P1 fact | GitHub dependency fact; one whose ticket merged tonight is done (#552) |
| A back-from-CI ticket fits under the cap and the solo rule | queue_rules.py | 125-133 | #115 | plumbing | — |
| plan(): start in queue order, one per free lane, under the cap; the lanes of parked tickets stay held | queue_rules.py | 141-174 | C37-C39 refactor, #115 | plumbing | — |
| Solo starts only when nothing runs; others go first until SOLO_WAIT (600 s), then drain | queue_rules.py | 10-12,148-151,166-169 | #458 | drop | Simplify: solo starts when its turn comes and the machine is empty |
| Wait texts for the board | queue_rules.py | 177-190 | #103 | drop | Board text |

#### night/say.py (39)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Every line is timed into night.log under the lock, and goes to the terminal unless the board shows it | say.py | 19-28 | 0.4.x | plumbing | — |
| A line's kind must be a StopKind (a string raises TypeError) | say.py | 22-23 | 0.9.x | drop | P2: no per-case kinds |
| Ticket notes and night warnings shown on the board | say.py | 30-39 | #103 (0.4.11) | plumbing | — |


### A.2 flows/, stops.py, kinds.py


#### stops.py (87 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 1 | Ctrl+C is `Stopped` (a BaseException), so the error handlers don't catch it | stops.py | 8-10 | 0.4.x (Ctrl+C transitions) | plumbing | The Ctrl+C path is still needed |
| 2 | `NightStop`: a stop that ends the whole night (for example a usage limit that resets too late) | stops.py | 13-14 | early | plumbing | Keep one night-level stop |
| 3 | `NetworkError`: a gh/git network failure after its tries stops its ticket, never the night | stops.py | 17-20 | 0.7.20 #237 (FU: a short network blip ended the night); #290 | P4 | This is the P4 rule itself |
| 4 | `GitHubDown`: gh got no answer for the whole outage wait, so its ticket stops as github-down and the CI wait stops looking | stops.py | 23-25 | 0.11.9 #447 (**RN**: a 3-minute GraphQL error cost half of a 13-ticket night) | P4 | Fold into the one retry-then-stop-ticket rule |
| 5 | `GitHubError`: gh refused (not a network failure), so it stops its ticket, not the night | stops.py | 28-30 | #447 | P4 | Same rule |
| 6 | `CommandFailed`: short message with no argument values, plus the full output for callers that parse it | stops.py | 33-40 | 0.11.10 #449 (PR body leaked into logs); #487 | plumbing | Keep the short-message hygiene |
| 7 | `TicketStop`: stop only this ticket (for example on maxBudgetUsd) | stops.py | 43-45 | early | plumbing | One ticket-level stop |
| 8 | `Reason` = text plus a required StopKind; a non-StopKind raises TypeError | stops.py | 48-57 | 0.10.1 #352 | P2 | Becomes done/question/blocked plus the agent's words |
| 9 | Plain text with no kind files under the `stop` catch-all | stops.py | 60-67 | #352 | P2 | No per-case kinds |
| 10 | `crash()`: rate-limit wording in an error means kind `github`, else `crash` | stops.py | 70-72 | 0.4.2 #14 gaps | drop | Regex on error text; P4 already handles outside failures |
| 11 | `stop_of`: while stopping, an error is Ctrl+C's echo, so no reason | stops.py | 78-79 | 0.12.6 #504 | plumbing | Needed so Ctrl+C doesn't mis-file every ticket |
| 12 | `stop_of`: NetworkError maps to github-down "network error: ..." | stops.py | 82-83 | #237 #447 | P4 | |
| 13 | `stop_of`: GitHubError saying "issue gone" maps to plain stop, otherwise `github` | stops.py | 84-86 | 0.12.3 #507 (**RN**: deleted spec issue showed as a raw GraphQL error filed as rate limit) | P2 | Report GitHub's words, no classification |

#### kinds.py (250 lines): StopKind and GAPS (each kind has a what/check/ticket-title gap)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 14 | StopKind enum: typos fail at definition, printed by name | kinds.py | 12-53 | 0.10.1 #352 | P2 | 31 kinds become 3 outcomes plus the agent's own text |
| 15 | GAPS: each kind gets a "how to check it" text and a proposed ticket title, found by the script, never by an agent | kinds.py | 6-9, 56-250 | 0.4.2 #14 | skill | Gap triage text belongs in the morning/report skill, not code |
| 16 | kind `unfinished`: night ended with a ticket still running (killed by sleep or a closed terminal) | kinds.py | 57-62 | #14 | plumbing | One "night died" fact from results.json (status still running) |
| 17 | kind `crash`: an unexpected error stopped the night | kinds.py | 63-68 | #14 | P2 | A blocked stop plus its traceback |
| 18 | kind `github`: rate limit or GitHub errors | kinds.py | 69-74 | #14 | P4 | |
| 19 | kind `github-down`: GitHub or the network didn't answer for a while | kinds.py | 75-80 | #447 | P4 | |
| 20 | kind `usage`: a usage limit stopped or paused the night | kinds.py | 81-86 | #14 | plumbing | The usage-limit pause lives in the agent runner; one reason |
| 21 | kind `new-issues`: new issues stopped the night | kinds.py | 87-91 | #14 | drop | Out of flows; a queue rule |
| 22 | kind `setup`: the repo's setup failed or ran over | kinds.py | 92-96 | 0.6.3 #223 (FU) | P2 | Command failed: blocked plus output |
| 23 | kind `worktree`: a ticket's worktree didn't open | kinds.py | 97-103 | 0.11.6 #436 (**RN**: an old night's leftover worktree) | P4 | Command failed, ticket stops with git's words |
| 24 | kind `question`: an agent stopped on a question or blocker | kinds.py | 104-109 | v0.1 | P2 | The core outcome |
| 25 | kind `ci`: CI went red | kinds.py | 110-115 | #14 | P3 | GitHub's check names and logs |
| 26 | kind `rebase`: tickets conflicted on the night branch | kinds.py | 116-121 | #14 | P2 | Rebase agent says blocked |
| 27 | kind `unmerged`: GitHub refused to merge a green PR | kinds.py | 122-127 | #14 | P3 | Report GitHub's refusal text |
| 28 | kind `push-rejected`: GitHub's rules rejected a push | kinds.py | 128-134 | 0.11.15 #487 (AU: used to stop the night) | P3 | GitHub's words |
| 29 | kind `no-ci`: a PR got no checks | kinds.py | 135-141 | 0.7.8 #262 | P1 fact | "Merged only what CI checked" stays a fact |
| 30 | kind `slow-ci`: CI ran past the 60-minute wait | kinds.py | 142-146 | v0.1 CI_TIMEOUT | P4 | A timeout is one more outside failure |
| 31 | kind `agent-error`: a claude -p run failed twice | kinds.py | 147-152 | 0.4.40 #183 | P4 | Retry, then stop the ticket |
| 32 | kind `budget`: an agent run hit maxBudgetUsd | kinds.py | 153-158 | #14 | P2 | Blocked with the runner's words |
| 33 | kind `review`: ticket review findings stopped a ticket | kinds.py | 159-164 | 0.4.0 #7 | P2 | Review agent says blocked/question |
| 34 | kind `claim`: the script found an agent's claim untrue | kinds.py | 165-171 | 0.9.17 #320 | drop | Script-judging-agent goes; the review judges (P1) |
| 35 | kind `tests-changed`: an agent changed the acceptance tests | kinds.py | 172-180 | 0.4.10 #101, 0.9.2 #321 | P1 fact | Protected test files changed: the one test fact |
| 36 | kind `test-wrong`: an agent said a test is wrong | kinds.py | 181-189 | 0.10.17 #373 | P2 | A question outcome with the agent's words |
| 37 | kind `test-guard`: git diff of the protected lines failed | kinds.py | 190-195 | 0.10.5 #368 | P4 | A git failure stops its ticket |
| 38 | kind `no-change`: agent said done with no commit | kinds.py | 196-200 | #14; 0.12.4 #505 | P1 fact | "Branch has a commit" is a fact; whether no-commit is OK is for the review |
| 39 | kind `closed`: a person closed the PR | kinds.py | 201-205 | #14 | P3 | GitHub state CLOSED |
| 40 | kind `changed-by-person`: a person changed the ticket's branch or issue during the night | kinds.py | 206-211 | 0.4.25 #146 | P1 fact | Head not ours means don't merge, a git fact |
| 41 | kind `edited`: issue text changed after the night started | kinds.py | 212-216 | #146 | drop | Body-hash check of meaning; rare; prep owns the text |
| 42 | kind `denied`: an agent was refused a tool | kinds.py | 217-222 | #14 | P2 | Agent says blocked; run file shows the denial |
| 43 | kind `review-run`: the night review or its fix didn't finish | kinds.py | 223-227 | #14, #440 | P2 | |
| 44 | kind `config`: a config or label problem | kinds.py | 228-233 | #14, #62 | drop | Preflight/prep handle it, not the flow |
| 45 | kind `not-started`: queued tickets never started | kinds.py | 234-238 | #14; #507 | P2 | |
| 46 | kind `outlier`: one ticket cost or took far more than the others | kinds.py | 239-244 | #14 | skill | A report-skill observation |
| 47 | kind `stop`: the catch-all | kinds.py | 245-249 | #14 | P2 | |

#### flows/flow.py (126 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 48 | Night order: open, queue, second try, end | flow.py | 52-62 | 0.11.7 #440 | plumbing | Main loop |
| 49 | Second try only if the night itself didn't stop | flow.py | 57 | #447 | P4 | |
| 50 | All second tries share one 30-minute GitHub wait (`SECOND_TRY_WAIT`) | flow.py | 18, 59 | 0.11.16 #463 | P4 | One backoff policy |
| 51 | Write the pid into results.json before preflight (signals a running night; lost-night detection) | flow.py | 73-75 | 0.11.x | plumbing | Lock against a second `start` |
| 52 | Open steps: preflight, open, protection check, clear tmp, retry cut-off cleanup, clear kept work (#482), record kept work (#448), known failures | flow.py | 70-88 | #440 #448 #482 #112 | plumbing | Keep preflight and known failures; drop kept-work steps |
| 53 | End: run the review only if a ticket merged and the night CI isn't done; resume the CI only if the review is done | flow.py | 96-100 | 0.12.6 #504 | drop | Resumable end chores add a lot of state; just rerun the review |
| 54 | The `ended` flag: a crash after the end chores start runs none twice | flow.py | 50, 101 | 0.11.16 #467 | drop | |
| 55 | Each end chore runs on its own: a failure is logged as crash and the next one goes on | flow.py | 102-126 | #467 (AU: one failing chore made the night impossible to finish) | plumbing | Simple try/except per chore |
| 56 | Each finished end chore is recorded so `--resume` skips it | flow.py | 111, 125-126 | #504 | drop | |
| 57 | End chores: undo stopped, clear worktrees, clear labels, list a person's commits, clear tmp, branch state, describe | flow.py | 102-110 | #440 #467 | plumbing | Keep cleanup and describe; "person commits" can go |

#### flows/ticket_flow.py (554 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 58 | `CARRIED`: a kept ticket's record fields go to the next night | ticket_flow.py | 31-41 | 0.11.9 #448 | drop | Kept work across nights: big state, rare |
| 59 | After a stop, wait up to 10 s (polling every 2 s) for a merge the stop cut short | ticket_flow.py | 49-51 | 0.12.6 #504 | drop | P3: the next night or the report reads the PR state |
| 60 | Setup runs with a timeout; running over stops only the ticket (`setup`) | ticket_flow.py | 63-67 | 0.6.3 #223 (FU: watch-mode test runner hung the night) | plumbing | Command timeout is generic plumbing |
| 61 | Setup that fails (non-zero) stops the **night** | ticket_flow.py | 68-70, 137-139 | early | P2 | Reported as blocked; whether it is night-wide can be one line |
| 62 | Copy only the git-ignored env files `envFiles` names, logging each copy and each skip | ticket_flow.py | 73-80 | 0.11.1 #419 (secrets) | plumbing | Safety; keep |
| 63 | Drop review findings whose `file:line` isn't a real line (logged as `claim`) | ticket_flow.py | 83-89 | 0.9.17 #320 | skill | The review skill asks for real pointers; no script check |
| 64 | A review answer `partial: rejected` overrides the build's partial claim | ticket_flow.py | 92-96, 410-419 | #320 | skill | Judgement belongs to the review |
| 65 | On merge, follow-ups the ticket's runs resolved count as resolved | ticket_flow.py | 99-103 | #320 | drop | Report nicety |
| 66 | A ticket with kept work from an earlier night picks it up | ticket_flow.py | 127-129, 174-199 | #448 | drop | |
| 67 | Write the ticket file; a problem (edited issue, missing spec) stops the ticket | ticket_flow.py | 133-135 | #146 #507 | P2 | |
| 68 | Collect by-hand criteria and their commands for the night PR checklist | ticket_flow.py | 218-223 | 0.11.7 #440 | skill | Night PR text from the ticket |
| 69 | When the PR's "changed existing tests" changes after a CI fix's test-wrong, edit the PR body | ticket_flow.py | 151-156 | #359 | drop | |
| 70 | Second try: rerun from where the ticket stopped (open PR or not) | ticket_flow.py | 164-172, 201-216 | #447 #463 | P4 | |
| 71 | `own` = our pushed heads plus local HEAD; never a person's commit | ticket_flow.py | 213 | #479 (AU: second try could blame a person for our own push) | P1 fact | Keep the "heads we pushed" list |
| 72 | Branch name `ticket/<n>-<slug up to 40 chars>` | ticket_flow.py | 229-230 | early | plumbing | |
| 73 | Existing tests are measured from the night start tag, not an earlier ticket's commit | ticket_flow.py | 231-232 | 0.11.6 #437 | P1 fact | Base for the protected-tests fact |
| 74 | Record the ticket as started before assigning it (a crash leaves a trace) | ticket_flow.py | 235-236 | 0.4.x | plumbing | |
| 75 | Assign the issue to @me | ticket_flow.py | 238 | early | drop | Decision 13 (#558) |
| 76 | Warn about unknown labels (`config`) | ticket_flow.py | 241-247 | #62 | drop | Prep's job |
| 77 | Board tags from labels | ticket_flow.py | 248-249 | #62 | drop | UI |
| 78 | Free the ticket branch from an earlier night's worktree; one with uncommitted changes stops the ticket | ticket_flow.py | 253-272 | 0.11.6 #436 (**RN**) | plumbing | Remove a clean old worktree; anything else fails, P4 |
| 79 | Tests off (label): the build writes the tests, nothing guarded | ticket_flow.py | 280-281 | #62 | plumbing | Config switch |
| 80 | Every criterion by hand: skip the test writer, no guard | ticket_flow.py | 282-286, 308-314 | 0.9.2 #321 | skill | Test writer answers "no tests" itself |
| 81 | Test writer: a problem stops; the files and lines it added are recorded as protected | ticket_flow.py | 290-306 | 0.4.10 #101, #368 | P1 fact | The core fact: the test writer's commit |
| 82 | Test writer's `seams` go to the build | ticket_flow.py | 299 | 0.11.9 #445 | skill | Handoff text |
| 83 | Build test-wrong with protected tests leads to one test-writer answer, then the build runs again; with no protected tests it stops | ticket_flow.py | 324-333 | 0.10.17 #373 | P2 | Question outcome; the loop is skill protocol |
| 84 | After the build: the branch must hold a change since start (the test writer's commits count) | ticket_flow.py | 334-336 | 0.12.4 #505 (**RN**: correct test-only ticket thrown away) | P1 fact | "Commits exist" |
| 85 | Build's `partial` is recorded, so the issue stays open | ticket_flow.py | 337-339 | 0.7.16 #251 | P2 | Agent's own words |
| 86 | Keep the build's check record, summary and decisions for the review and the night PR | ticket_flow.py | 340-347 | 0.11.3 #424; #440 | skill | Handoff |
| 87 | Test-wrong: undo the agent's work back to its mark | ticket_flow.py | 358 | #373 | drop | The agent can be told not to commit on test-wrong |
| 88 | A second test-wrong in one ticket stops it, naming both and the answer | ticket_flow.py | 359-365 | #373 | P2 | Question |
| 89 | Test answer step: fixes the test or says it's right; its answer goes to later agents' handoff | ticket_flow.py | 366-377 | #373 | skill | |
| 90 | After a test answer, protected lines are re-read (`after_fix`) and file lists merged | ticket_flow.py | 378-380 | #373 | P1 fact | Protected set updated from git |
| 91 | Delete the partial handoff after the first review | ticket_flow.py | 393 | #320 | drop | |
| 92 | maxFixTries 0 with findings: stop `review` | ticket_flow.py | 400-406 | 0.4.0 #7 | plumbing | Budget check |
| 93 | No finding points at a real line, so no fix runs: stop `review` | ticket_flow.py | 428-435 | #320 | drop | |
| 94 | One review-fix try, then a second review of **all** findings; any still standing stops the ticket | ticket_flow.py | 421-462 | #7, #320 | P2 | Review agent outcome; the loop is generic |
| 95 | Findings left after the fix are kept for later fix agents (CI, rebase) | ticket_flow.py | 453-454 | #320 | skill | |
| 96 | The review gets the diff, stale-doc lines, the partial claim, findings and the check record | ticket_flow.py | 476-483 | 0.7.19 #259, #424 | skill | Review gathers its own facts |
| 97 | Review test-wrong leads to the test writer's answer, then the review runs again | ticket_flow.py | 484-488 | 0.11.12 #451 | P2 | |
| 98 | Drop the check record when the test changed (it's stale) | ticket_flow.py | 489-490 | #451 #424 | drop | |
| 99 | Script scans the diff for red flags (loosened lint/CI/test configs, disable comments, weakened tests); an unexplained one stops the ticket | ticket_flow.py | 494-505 | 0.11.3 #420; 0.11.14 #452 | skill | Judgement: the review skill's checklist |
| 100 | Red flags the review accepted are kept for the night PR | ticket_flow.py | 506-507 | #440 | skill | |
| 101 | `landed`: during a stop, read the PR state for a ticket that was inside its merge; merged means it is recorded and closed | ticket_flow.py | 509-536 | #504 | P3 | Ask GitHub on the next start |
| 102 | Merge is written before the comment/close; the close uses the tolerant call | ticket_flow.py | 538-554 | 0.11.16 #476 | plumbing | Order matters; keep |
| 103 | A ticket already stopped (Ctrl+C) that merged anyway stays stopped | ticket_flow.py | 542-546 | 0.4.x transitions; #504 | drop | Merged on GitHub means merged (P3) |
| 104 | A partial ticket's issue stays open with a comment | ticket_flow.py | 550-553 | #251 (issue closed wrongly) | plumbing | |

#### flows/merge_flow.py (265 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 105 | Red checks that were already failing on the default branch before the night: no fix, ticket stops `ci` | merge_flow.py | 22-30, 160-165 | 0.4.27 #112, #322 | skill | Give the CI fix the baseline; it says blocked |
| 106 | CI fix test-wrong is answered only if every red log names a test writer's file; otherwise stop with no test writer | merge_flow.py | 38-54, 235-239 | 0.10.27 (c2e562b), #359 (FU) | skill | Log-grep heuristic is judgement |
| 107 | Loop: rebase, check for a foreign push, push, CI wait, after-wait | merge_flow.py | 73-96 | #440 | plumbing | Core loop |
| 108 | Behind-only (strict up-to-date rule) rebases without using a rebase try | merge_flow.py | 95-96 | 0.11.15 #471 | P3 | Rebase whenever GitHub says behind/dirty, within one budget |
| 109 | Track tickets inside the merge call for the stop | merge_flow.py | 70-71, 98-107 | #504 | drop | |
| 110 | After a conflict, a clean rebase (no agent) still uses a rebase try, so a slow GitHub conflict can't loop | merge_flow.py | 109-124 | 0.4.35 #178 (SN 0.5.0) | P4 | A bounded loop in the generic budget |
| 111 | Don't push again a head already pushed (a defended test changed nothing) | merge_flow.py | 130-131 | #373 | plumbing | |
| 112 | Record pushed heads for the second try | merge_flow.py | 133-136 | #479 | P1 fact | |
| 113 | Open the PR on the first push | merge_flow.py | 137-141 | early | plumbing | |
| 114 | Free the machine slot during the CI wait; take it back before a fix or rebase | merge_flow.py | 144-151 | queue parking (0.10.x) | plumbing | |
| 115 | CI red: take a `ci` try from the budget, or stop "CI still red after N" | merge_flow.py | 166-171 | #7 maxFixTries | plumbing | One budget |
| 116 | Conflict is noted as a `rebase` gap; behind is only logged (no gap) | merge_flow.py | 172-179 | #471 #227 | P2 | |
| 117 | Rebase: the script starts the rebase and hands the conflicted files to rebase agents | merge_flow.py | 181-213 | 0.9.16 #322 | plumbing | |
| 118 | Rebase out of tries: abort the rebase, stop `rebase` | merge_flow.py | 190-198 | #178 | plumbing | |
| 119 | Rebase agent's problem stops the ticket | merge_flow.py | 209-210 | #322 | P2 | |
| 120 | Rebase is done only when the branch sits on the night branch (merge-base check) | merge_flow.py | 211-213 | #322 | P1 fact | Git can prove it |
| 121 | CI fix: one run with the failed checks' logs | merge_flow.py | 215-233 | 0.4.x | plumbing | |
| 122 | CI fix test-wrong gives its try back | merge_flow.py | 240-241 | 0.10.20 #359 | drop | |
| 123 | Wait inputs: issue snapshot, `requiredChecks`, the no-CI wait, merge methods (none for the night PR) | merge_flow.py | 244-265 | #382 #262 #440 | plumbing | |

#### flows/fix_budget.py (53 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 124 | maxFixTries per problem (ci, rebase), and twice that in fix-agent runs overall | fix_budget.py | 9-27, 49-53 | #7; 0.4.35 #178 | plumbing | Keep one per-ticket counter |
| 125 | A clean rebase counts against rebase tries but not the agent total | fix_budget.py | 11-12, 19-26 | #178 | drop | One counter is enough |
| 126 | `give_back`: a test-wrong's try is returned, its run still counts | fix_budget.py | 29-32 | #359 | drop | |
| 127 | The review fix is outside the budget (one try) | fix_budget.py | 12 | #7 | plumbing | |
| 128 | One test answer per ticket (`test_answer`) | fix_budget.py | 47 | #373 | P2 | |

#### flows/ci_wait.py (533 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 129 | "not mergeable"/"cannot be cleanly created" refusal means a conflict, so rebase | ci_wait.py | 27-30, 41-48 | 0.4.43 #196 (SN: a merge 3 s after another ticket's) | P3 | Read `mergeable`/`mergeStateStatus` after a refusal; no regex |
| 130 | "not up to date"/"out of date" refusal means behind, so rebase | ci_wait.py | 31-33 | 0.11.15 #471 (AU) | P3 | `mergeStateStatus == BEHIND` |
| 131 | "policy prohibits the merge" means a rule blocks it: stop, no rebase | ci_wait.py | 34-35, 44 | 0.11.15 #489 (AU) | P3 | Report GitHub's words |
| 132 | Strip gh's terminal advice (`X `, `--auto/--admin`) from refusals | ci_wait.py | 36-38, 388 | 0.11.15 | drop | Cosmetic |
| 133 | Gating checks = every Actions check plus `requiredChecks` from any app | ci_wait.py | 61-68, 446-451 | 0.10.16 #382 (AU: red code could merge) | P3 | Required checks and rulesets decide |
| 134 | Each loop: Ctrl+C raises Stopped | ci_wait.py | 200-201 | #504 | plumbing | |
| 135 | 60-minute CI timeout, then `slow-ci` stop (naming the runs still going) | ci_wait.py | 202-203, 438-439, 529-533 | v0.1 `CI_TIMEOUT`; #362 | P4 | Timeout is the retry limit |
| 136 | Network failure in a look: the look didn't happen; wait a poll and look again until the timeout | ci_wait.py | 205-212, 327-332 | 0.8.10 #290 (closed lid closed a green PR) | P4 | |
| 137 | Time spent waiting for GitHub doesn't count against the CI clocks | ci_wait.py | 165-175, 204, 210, 232 | #447 | P4 | Backoff owns its own clock |
| 138 | GitHubDown raises out of the wait | ci_wait.py | 207-208 | #447 | P4 | |
| 139 | Read the workflow run list only on a red look (to rerun) or a green look | ci_wait.py | 234-243 | #362 #380 | drop | Optimisation |
| 140 | Not green while any workflow run for the head sha is still going (a `needs:` job shows its check late) | ci_wait.py | 259-268, 485 | 0.10.10 #362 (AU) | P3 | Required checks; risky without them (see §4) |
| 141 | Run list unreadable: not green yet | ci_wait.py | 266-267 | #362 | drop | |
| 142 | Don't rerun a failed check until its run finished (GitHub refuses) | ci_wait.py | 280-292, 462-466 | 0.10.19 #380 (AU: an ordinary red ended the whole night) | P4 | A refused rerun is just a failed call |
| 143 | A failed check with no run (status, other app): wait for any run on the sha, then red | ci_wait.py | 290-291 | 0.10.19 #383 | P3 | |
| 144 | Rerun failed checks once; a refused rerun counts as red | ci_wait.py | 294-310 | #380; 0.7.11 #248 | P4 | Flaky retry |
| 145 | A red that the rerun fixed is a note, not a gap | ci_wait.py | 308-309 | #248 | drop | |
| 146 | No check on the head within 5 min (and none required): stop `no-ci`, "merges only what CI checked" | ci_wait.py | 312-325, 496-497 | 0.7.8 #262 | P1 fact | Keep: green needs at least one check |
| 147 | Before the merge: issue body hash differs from the snapshot, so stop `edited` | ci_wait.py | 337-339, 356-366 | 0.4.25 #146 | drop | Meaning check of the text; rare |
| 148 | Mark inside/outside the merge call around the call | ci_wait.py | 340-348 | #504 | drop | |
| 149 | Merge refusal noted; `unmerged` gap unless a rebase fixes it | ci_wait.py | 349-353 | 0.6.4 #227 | P2 | |
| 150 | Merge with `--match-head-commit <sha>` | ci_wait.py | 368-384 | 0.4.x (77b6504, the self-merge) | P1 fact | Never merge a head we didn't check |
| 151 | Merge-method fallback: rebase, squash, merge on a "method not allowed" refusal | ci_wait.py | 372-396 | 77b6504; METHOD_REFUSED | P3 | Read allowed methods once (or let gh pick) |
| 152 | Network error in the merge call is not a refusal (it may have merged); the next look tells | ci_wait.py | 385-386 | #290 | P4 | |
| 153 | A gh call slower than 60 s (rate-limit wait) resets stall tracking | ci_wait.py | 409-410 | 77b6504 `SLOW_CALL` | drop | |
| 154 | A new head commit resets greens, merges, reruns and refusals | ci_wait.py | 415-419 | early | plumbing | |
| 155 | PR MERGED (by anyone) means done | ci_wait.py | 431-432 | early | P3 | |
| 156 | PR CLOSED means stop `closed` | ci_wait.py | 433-434 | #14 | P3 | |
| 157 | DIRTY or `mergeable == CONFLICTING` (drafts) means a conflict | ci_wait.py | 436-437 | #440 | P3 | |
| 158 | Head sha not in our pushed heads means stop `changed-by-person` | ci_wait.py | 440-442 | #146 #479 | P1 fact | |
| 159 | A rerun check's old link is stale and not counted; a rerun or required check not shown yet is not green | ci_wait.py | 449, 470, 480-484 | #380 #382 | plumbing | |
| 160 | Merge only after 2 green looks in a row (`GREEN_POLLS`) | ci_wait.py | 487, 493 | 0.4.x 77b6504 | P3 | gh merge with required checks makes it moot |
| 161 | At most 3 merge calls per head (`MERGE_TRIES`) | ci_wait.py | 493-495 | 77b6504 | P4 | |
| 162 | Green but nothing changing for 12 min (`STALL_LIMIT`): stop `unmerged` with GitHub's last refusal | ci_wait.py | 498-499, 519-526 | 0.4.0 #59 | P4 | |
| 163 | Night PR: required checks don't gate (drafts may skip them); green ends the wait, never merged | ci_wait.py | 252-253, 482 | 0.11.7 #440 | plumbing | |
| 164 | After a merge: "head/base branch was modified" means look again | ci_wait.py | 513 | MOVED regex | P4 | Retry |
| 165 | Any other refusal: stop `unmerged` with GitHub's words | ci_wait.py | 513-515 | #489 | P3 | |

#### flows/review_flow.py (270 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 166 | Review and night CI recorded as end chores; `resume_ci` skips a done review | review_flow.py | 25-27, 60-62, 71-79 | 0.12.6 #504 | drop | |
| 167 | A failed review or fix never loses the night's report (catch everything, log `review-run`) | review_flow.py | 64-65, 99-102, 119-122, 220-222 | 0.11.7 #440, #467 | plumbing | |
| 168 | Setup failed: the review reads only, and review.md says so | review_flow.py | 30-32, 86-91 | #440 | skill | Review skill text |
| 169 | Night review findings filtered to real `file:line` | review_flow.py | 95 | #320 | skill | |
| 170 | Night PR opened only after the review fix merged, so CI runs once | review_flow.py | 105-118 | #440 | plumbing | |
| 171 | Night PR CI stop: the PR stays an open draft, with why in the record | review_flow.py | 119-125 | #440 | plumbing | |
| 172 | Night fixes may not change any ticket's protected test lines (all of them merged) | review_flow.py | 129-131, 244-248 | 0.11.6 #437 | P1 fact | |
| 173 | A terminal stop (Ctrl+C or hang-up) is untagged, not a gap | review_flow.py | 144-147, 223-225 | #504 | P2 | |
| 174 | A NightStop during the review stops the night | review_flow.py | 156-157 | #504 | plumbing | |
| 175 | Fetch the night-start refs; exclude worktree extras when `start` never ran in this clone | review_flow.py | 160-172 | #322 | plumbing | |
| 176 | Night start tag missing: stop the review before its agent | review_flow.py | 174-186 | 0.9.16 #322 | P1 fact | Git proves it |
| 177 | Review problem: review.md says it stopped; a re-run's findings replace the last fix | review_flow.py | 194-202 | #440 | plumbing | |
| 178 | Setup error: the night fix doesn't run | review_flow.py | 216-217 | #440 | P2 | |
| 179 | fix.json status: running, stopped, left (to the owner), merged | review_flow.py | 209-235 | #440 #512 | plumbing | |
| 180 | Night fix done with no commits and every finding left to the owner: not a stop, no gap, "left" | review_flow.py | 229-231, 252-259 | 0.12.9 #512 (**RN**: the review found a change crossing an owner note; it was recorded as "done but no commits" and the report said merge) | P2 | This is the "question" outcome |
| 181 | Done with no commits and a finding unaccounted for: stop (`left_all`) | review_flow.py | 255-257 | #512 | P2 | |
| 182 | "Fixed" only where the script sees a change for that finding | review_flow.py | 260-262 | 0.4.23 #136 | skill | Judgement of a link; the review can say it |
| 183 | Night fix branch `review-fix/<date>-HHMMSS`, own budget, taken to merged like a ticket | review_flow.py | 241, 268-269 | #440 | plumbing | |
| 184 | Fix PR body made quiet (no @-mentions or closing words) | review_flow.py | 265 | 0.11.x #484 L7 | plumbing | |

#### flows/night_pr.py (118 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 185 | Reuse an open night PR (from an earlier start), else open a draft | night_pr.py | 33-70 | #440 | plumbing | |
| 186 | night-flow never merges the night PR | night_pr.py | 3, 80 | #440 | P3 | Rulesets plus never calling merge |
| 187 | Night PR green, or merged by hand: done | night_pr.py | 81-82 | #440 | plumbing | |
| 188 | Night PR conflicts with the default branch: stop "/night-flow:morning helps" | night_pr.py | 83-90 | #440 | P2 | |
| 189 | Red, and setup failed: stop with no CI fix | night_pr.py | 91-94 | #440 | P2 | |
| 190 | Night PR CI fix goes through its own `review-fix/...-ci-` PR into the night branch, never a push to it | night_pr.py | 98-118 | 0.11.7 #440 | P3 | A ruleset protects night/**; the push-branch rule (#203) also enforces it |
| 191 | The CI fix worktree runs setup; failure stops | night_pr.py | 107-109 | #440 | P2 | |

#### flows/second_try.py (91 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 192 | After the queue, each github-down ticket gets one more try | second_try.py | 1-2, 42-59 | 0.11.9 #447 (**RN**) | P4 | Generic retry |
| 193 | Never a ticket stopped for its own reasons | second_try.py | 32-33, 51 | #447 | P4 | |
| 194 | Once a night (`secondTry` list) | second_try.py | 46, 55 | #447 | P4 | |
| 195 | Work Ctrl+C already kept is not retried | second_try.py | 50-51 | #480 (AU: crash on a removed worktree) | drop | |
| 196 | Where to restart: open PR with no red goes to merge; pushed with no PR opens one; else redo | second_try.py | 20-27 | #447 | P4 | |
| 197 | GitHub still down: stays stopped, the end keeps its work | second_try.py | 66-71 | #448 | P4 | |
| 198 | Redo: unlabel, undo; if its PR merged meanwhile, done | second_try.py | 73-79 | #447 | P3 | |
| 199 | Second tries go back to the queue and run side by side under the cap and lanes | second_try.py | 82-87 | 0.11.16 #463 | P4 | |
| 200 | Remove the stop label when it runs again | second_try.py | 89-91 | `STOP_LABEL` | plumbing | |

#### flows/ticket_branch.py (245 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 201 | Deleting a branch GitHub doesn't have is no error | ticket_branch.py | 13, 178 | 0.4.36 #179 | plumbing | |
| 202 | The CI fix gets the last 20,000 characters of each failed log | ticket_branch.py | 15, 202 | 0.10.27 (c2e562b) | plumbing | |
| 203 | night-flow pushes only `ticket/` and `review-fix/` branches; anything else raises | ticket_branch.py | 16-17, 87-91 | 0.11.7 #440 | P1 fact | A cheap safety invariant; keep |
| 204 | Push rejected by rules (GH0xx, "rule violations", declined, protected): stop `push-rejected` with GitHub's words | ticket_branch.py | 18-20, 212-216 | 0.11.15 #487 (AU: stopped the night) | P3 | Any failed push stops its ticket with git's words (P4) |
| 205 | Stale lease or "fetch first": the branch moved on GitHub, stop `changed-by-person` | ticket_branch.py | 21-22, 217-224 | #487 #146 | P1 fact | `--force-with-lease` is the fact; any reject stops |
| 206 | `[remote rejected]` (GitHub internal): a NetworkError, so retried | ticket_branch.py | 23-24, 225-226 | #487 | P4 | |
| 207 | A kept branch rebases `--onto` only its own commits | ticket_branch.py | 27-39 | #448 | drop | |
| 208 | Rebase without gpgsign or hooks (they can wait on a person) | ticket_branch.py | 59-61 | 0.11.10 #464 (AU) | plumbing | Keep |
| 209 | Rebase that stops leaves the conflicted files for the agent | ticket_branch.py | 61-63 | #322 | plumbing | |
| 210 | Before a push: the remote head is not ours, so stop `changed-by-person` | ticket_branch.py | 75-82, 240-245 | 0.4.25 #146 | P1 fact | Overlaps #205; keep one |
| 211 | Push `--no-verify --force-with-lease` | ticket_branch.py | 93-104 | #464 | plumbing | |
| 212 | PR bodies signed (night-flow marker) | ticket_branch.py | 123, 154 | early | plumbing | |
| 213 | Find a branch's open PR; retarget a kept PR to tonight's base | ticket_branch.py | 127-146 | #447 #448 | drop | Kept work goes |
| 214 | After merge: delete the branch on GitHub, then the worktree, then the local branch (in that order) | ticket_branch.py | 156-170 | 0.10.14 #385 (a partial ticket could never rerun); #179 | plumbing | Or `gh pr merge --delete-branch` (P3) |
| 215 | Branch delete retried once; one GitHub keeps is logged | ticket_branch.py | 172-184 | #484 L9 | P4 | |
| 216 | Failed logs by job id (matrix and reusable workflows), else run log, else "" | ticket_branch.py | 186-203 | 0.10.27 | plumbing | |
| 217 | `push_answer`: pull GitHub's `remote:` lines and git's `!` lines out of the output | ticket_branch.py | 230-237 | #487 | plumbing | |

#### flows/ticket_files.py (174 lines)

| # | Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 218 | Issue body changed since the night's snapshot: stop `edited` before starting | ticket_files.py | 36-44 | #146 | drop | Same as #147 |
| 219 | Write ticket.md, spec.md, tonight.md and the baseline into the worktree | ticket_files.py | 45-52, 64-69 | #112 #440 | plumbing | |
| 220 | Missing spec issue: stop `not-started` with a plain message | ticket_files.py | 71-83 | 0.12.3 #507 (**RN**) | P4 | A gh failure stops its ticket with GitHub's words |
| 221 | Only trusted comments go into spec.md; notes.md = the latest trusted NOTES comment | ticket_files.py | 84-87 | 0.12.8 #515 | plumbing | Trust filter is security |
| 222 | Protected-tests handoff file | ticket_files.py | 54-57 | #101 | P1 fact | |
| 223 | Test-answer handoff file | ticket_files.py | 59-62 | #373 | skill | |
| 224 | PR body from pr.md or the summary; review folded in; cut at MAX_BODY | ticket_files.py | 90-105, 170-174 | 0.3.1 #54 | plumbing | |
| 225 | Evidence images copied to the night folder (no symlinks), never pushed | ticket_files.py | 107-122 | 0.5.3 #202 | plumbing | |
| 226 | Changed existing tests: test files that existed at merge-base and had lines changed or removed; appended-only doesn't count | ticket_files.py | 124-152 | #373; 0.11.14 #452 | P1 fact | A git list; the review judges weaker or not |
| 227 | Night review handoff: merged tickets, baseline, only the first spec | ticket_files.py | 154-167 | #440 | plumbing | |

**Row count: 227.**


### A.3 git/, agent/, steps/, hooks/


| # | Rule (plain words) | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|---|
| 1 | A diff's file header ends at its first hunk, so a `-- comment` line is content | git/diff_text.py | 20 | 0.11.14, #484 L3, AU | drop | Only feeds red flags / stale docs, which leave the script |
| 2 | A removed line re-added unchanged (moved, or last line without newline) is no change | git/diff_text.py | 4 | 0.11.14, #452, RN (5 false "changed tests" notes in one night) | drop | Line-level only; file-level check doesn't need it |
| 3 | Parse `-U0` hunks (old start, count, added, removed) | git/diff_text.py | 15 | 0.11.6, #437 | drop | Plumbing for line-level existing-tests check |
| 4 | Fix steps (CI fix, review fix, night fix) may not remove/change a line a test file had at the ticket's start | git/existing_lines.py | 25 | 0.9.2, #321 AU; 0.11.6 #437 RN | P1 fact | Keep as file-level: "no file that was a test at night start was modified/deleted by a fix step, unless reviewed" |
| 5 | An insert inside an existing test counts as a change; a whole new test appended/inserted (def/it/test/func/fn... regex, decorator, indent, opener heuristics, 8 languages) does not | git/existing_lines.py | 55 | 0.11.14, #452 RN | drop | Heuristic parsing of code; replace with file-level fact + review judgement |
| 6 | A line added since the night start (an earlier ticket tonight) is not "existing" | git/existing_lines.py, agent_step.work_start | 15 | 0.11.6, #437 RN (chain night: ticket B stopped for extending A's new file, 3 dependents never started) | P1 fact | Base = night start tag; file-level "existed at tag" keeps this for free |
| 7 | A failed `git diff` throws; empty output must not turn the guard off quietly | git/git_reads.py, agent_step.guard_read | 15 | 0.10.11, #368 AU | P4 | Any failing git call = retry then stop its ticket |
| 8 | Changed-file lists via `-z`, `--no-renames`, never quoted | git/git_reads.py, which_tests.py | 6 | 0.11.14, #484 L4 AU | plumbing | Needed for any file-level fact |
| 9 | Read a file's lines at a ref; file exists at ref | git/git_reads.py | 10 | 0.4.10 | plumbing | Mechanics |
| 10 | After a run stopped at its time limit, remove `index.lock` and abort a rebase/merge it started (not one the script started) | git/half_done.py, agent_run.stopped_late | 50 | 0.11.8, #465 AU | plumbing | Keep 5 lines: before a retry, reset worktree to the run's start mark |
| 11 | Rebase check: a commit git dropped because the night branch already has its change is not "dropped" (patch un-applies in a temp index) | git/held_changes.py | 26 | 0.11.14, #484 L12 AU | drop | Edge of an edge; rebase agent's own words + CI |
| 12 | Protect exactly the hunks the test writer added; no other agent may change them | git/protected_lines.py | 25 | 0.4.10, #101 RN (first real night: ticket thrown away for editing a non-test-writer line in a shared e2e file) | P1 fact | Becomes file-level: test-writer files byte-identical, or reviewed (see section 3) |
| 13 | Blank-only blocks and blank edges of a block are ignored | git/protected_lines.py | 8 | 0.4.10 | drop | Line-level detail |
| 14 | Block intact = its lines found in order; lines added around or between are fine | git/protected_lines.py | 30 | 0.4.10, #101 | drop | Line-level matcher |
| 15 | A test-writer test moved unchanged to another file is intact | git/protected_lines.py (`missing`, elsewhere) | 15 | 0.4.23, #135 (false alarm) | drop | File-level fact flags it; review approves |
| 16 | Stop only for lines intact at step start and broken at HEAD (don't blame a step for an earlier break) | git/protected_lines.py (`broken`) | 8 | 0.4.23, #134 | drop | Fact is checked once at merge time, not per step |
| 17 | After the test writer's fix-mode commit, re-snapshot protected lines (its kept lines + every line it wrote) | git/protected_lines.py (`after_fix`) | 25 | 0.10.12, #373 D | P1 fact | Trivial file-level: snapshot = test writer's last commit |
| 18 | Union of all tickets' protected lines for night-level fixes | git/protected_lines.py (`merge_protected`) | 7 | 0.4.23 | P1 fact | Union of test-writer file sets |
| 19 | Handoff `protected-tests.md`: lists the protected lines and the one allowed change (timeouts) | git/protected_lines.py | 17 | 0.4.10, 0.12.5 | skill | List the files; rule text already in ticket/ci-fix/review-fix/fix skills |
| 20 | A protected line may change only to add/raise a test's own timeout: jest/vitest `}, N)` closing a test/hook call, `{ timeout: N }` after the name, pytest `@pytest.mark.timeout(N)` above a test; never 0, never lower, body unchanged | git/timeouts.py + protected_lines.kept_from | 115 | 0.12.5, #506 RN (night PR stopped: CI fix shared a TS program in beforeAll with a 60 s limit for a 5.4 s test, kept every assertion) | drop | Exactly the kind of judgement P1 sends to a review agent; regex per framework |
| 21 | Check-config paths (eslint, tsconfig, ruff, mypy, pytest.ini, pyproject, jest/vitest/playwright configs, prettier, pre-commit, gitlab/circleci, workflows) changed = red flag | git/red_flags.py | 20 | 0.11.3, #420 RP (agent added `@ts-ignore` and turned `ban-ts-comment` off; review passed it) | skill | Review skill: "list any loosened check config"; workflows part stays a fact (row 33) |
| 22 | Deleted test file / removed-or-changed lines of a test = red flag, worded "existing" vs "added earlier tonight" | git/red_flags.py | 20 | 0.11.3 #420; 0.11.6 #437 | skill | Review already gets the diff and changed-tests.md |
| 23 | New disable comments (`@ts-ignore`, `eslint-disable`, `noqa`, `type: ignore`, `.skip/.only`, `xit`, `@Disabled`, `[Ignore]`...) not merely moved = red flag | git/red_flags.py | 15 | 0.11.3 #420; 0.11.14 #452 | skill | One sentence in the review skill; a grep the agent can run |
| 24 | One red flag per file; config flag wins over test flag | git/red_flags.py | 5 | 0.11.14, #452 RN (playwright config flagged twice) | drop | Formatting of a hint |
| 25 | A red flag the review leaves unexplained stops the ticket | agent/steps/ticket_review.py (`unexplained`) + red_flags_md | 12 | 0.11.3, #420 | P2 | Review's answer is the verdict (done / question / blocked) |
| 26 | Red flags the review accepted go into the night PR's risks; one it called a finding (`finding 2`, regex) does not | agent/steps/ticket_review.py (`accepted`, AS_FINDING) | 15 | 0.11.7 #440; 0.11.12 #484 L6 AU | drop | Review writes its own risks line (P2 own words) |
| 27 | Doc lines naming a 4+ char token the diff removed and no code still uses go to the review as findings | git/stale_docs.py | 45 | 0.7.19, #259 RP (removed field still in 4 doc lines; both reviews missed it) | skill | Review skill: "grep docs for names you removed"; agent can run git grep |
| 28 | Stale docs: skip lockfiles/generated files, cap 10 000 names, patterns via `-f` file (ARG_MAX) | git/stale_docs.py | 20 | 0.11.14, #477 AU | drop | Goes with row 27 |
| 29 | Stale docs: CHANGELOG lines excluded; at most 20 hits listed | git/stale_docs.py | 8 | 0.7.19 | drop | Goes with row 27 |
| 30 | Test-path rule: tests/spec/__tests__/e2e/cypress/fixtures/__mocks__/testdata/__snapshots__ dirs, `*.test.*`, `test_*`, conftest, tests.py, `.snap`, test tool configs, .NET/Xcode/JVM capitalised names | git/which_tests.py | 25 | 0.4.10 #101; 0.9.2 #321; 0.10.18 #386; 0.11.14 #475 | plumbing | Needed by rows 4, 37; keep a short regex (common layouts), drop language long tail |
| 31 | Edited tests = files that were tests at base and are M or D (new files never count) | git/which_tests.py | 12 | 0.9.2, #321 | P1 fact | Core of file-level existing-tests fact |
| 32 | Worktree env: drop the owner's `VIRTUAL_ENV`, worktree `.venv/bin` first on PATH, worktree + `src/` on PYTHONPATH | git/worktrees.py | 25 | 0.4.28, #116 (owner venv made worktree tests import main checkout code) | plumbing | Silent wrong test results otherwise |
| 33 | No fix step may change `.github/workflows/` | git/which_tests.py WORKFLOWS + agent_step.changed_tests | 5 | 0.9.2, #321 AU | P1 fact | A PR's workflow runs as the PR wrote it; GitHub can't stop a PR loosening its own CI |
| 34 | Each `<folder>/.venv/bin` one level down also on PATH (monorepo) | git/worktrees.py | 6 | 0.10.6, #361 | drop | `setup` command's business |
| 35 | `PYTHONDONTWRITEBYTECODE=1`; info/exclude gets `.night-flow/`, `.venv/`, `__pycache__/` | git/worktrees.py | 15 | #116, #361 | plumbing | Keeps handoff files and venvs out of agent commits |
| 36 | Setup runs with `POETRY_VIRTUALENVS_IN_PROJECT=true` | git/worktrees.py | 3 | 0.4.28 | drop | Config `setup` can set it |
| 37 | Copy only the `envFiles` named, only if git-ignored and present; none by default | git/worktrees.py | 20 | 0.7.12 #263; 0.11.1 #419 RP (a copied `.env.local` pointed at the owner's real data store) | plumbing | Safety; keep |
| 38 | Open/close worktrees only inside tonight's `<state>/wt/`; never touch another path | git/worktrees.py | 20 | 0.4.19 | plumbing | Safety against removing the owner's checkout |
| 39 | Before opening a ticket worktree, remove an earlier night's worktree holding its branch, unless it has uncommitted changes | git/worktrees.py (`free_branch`, `earlier_nights`) | 30 | 0.11.6, #436 RN (0.4.x leftover worktree blocked `git worktree add` days later) | plumbing | Keep simplified: force-remove our own old worktrees |
| 40 | Outside a git repo: one-line exit, no traceback | git/worktrees.py | 4 | early | plumbing | UX |
| 41 | Mark (HEAD + untracked) and undo an agent's commits/edits/new untracked files back to it | git/worktrees.py | 18 | 0.10.12 #373 | plumbing | Reused for retries (row 10) |
| 42 | `claude -p` denies `git push`, `gh pr merge`, `gh issue`, `gh api` by prefix | agent/agent_command.py | 6 | v0.1; issue-edit rule (0.4.x) | plumbing | Defence in depth; hook does the real block |
| 43 | Repo settings only (`--setting-sources project`), `--strict-mcp-config` + repo `.mcp.json`, plugin dir for the guard | agent/agent_command.py | 8 | 0.4.x | plumbing | Isolation from owner's skills/hooks |
| 44 | `--permission-mode auto`, no prompts; `--json-schema` structured answer | agent/agent_command.py | 8 | v0.1 | plumbing | P2 answer shape lives here |
| 45 | `--max-budget-usd` per run | agent/agent_command.py | 2 | v0.1, #52 | plumbing | Cost cap |
| 46 | No background tasks (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`), Bash timeouts 30 min | agent/agent_launch.py | 6 | 0.11.1, #417 RP (agent backgrounded an 8-min check, ended turn, was forced to answer `blocked`) | plumbing | 3 env vars; cheap and removes a whole failure class |
| 47 | A `claude -p` may run at most 3 h, then its group is killed and it counts as a failed run | agent/agent_launch.py | 8 | 0.11.8, #465 AU | P4 | One outside-call timeout + retry rule |
| 48 | Each run: own `TMPDIR`, a `NIGHT_FLOW_RUN` mark; after it, stop every marked process | agent/agent_launch.py, agent_processes.py | 70 | 0.4.10, #109 RN (first real night: agent's chained cleanup of a real-data copy and test servers) | plumbing | Leftover servers hang a night; simplify (process group is most of it) |
| 49 | Agent output to files, not pipes (a leftover server would hold the pipe) | agent/agent_launch.py | 6 | 0.4.10, #109 RN | plumbing | Mechanics |
| 50 | Own process group; Ctrl+C stops the group; agents table for the board | agent/agent_launch.py | 20 | early | plumbing | Mechanics |
| 51 | `CI=1` for every agent and command | agent/agent_launch.py | 1 | 0.6.3, #223 FU (watch mode hung a night) | plumbing | One line |
| 52 | Agents never sign commits: `commit.gpgsign=false` via `GIT_CONFIG_COUNT` after the owner's, and `GIT_CONFIG_PARAMETERS` for git < 2.31 | agent/agent_launch.py | 15 | 0.11.13, #464 AU | plumbing | Keep, simplify to `GIT_CONFIG_PARAMETERS` only |
| 53 | Hook writes the agent's current Bash command for the live board | hooks/now.py, agent_launch.running_command | 45 | 0.11.4, #425 D | drop | Nice-to-have UI |
| 54 | Detect a budget hit (`error_max_budget_usd` / `budget_exhausted`) and stop only that ticket | agent/agent_output.py, agent_run.read | 15 | 0.4.x #52 | P2 | Budget hit = blocked with claude's own words, ticket stops |
| 55 | A `blocked` forced by a background-task notification (origin / result_index) runs once more | agent/agent_output.py, agent_run.ask | 15 | 0.11.1, #417 RP | drop | Background tasks are disabled (row 46); P4 retry covers the rest |
| 56 | Detect the usage limit (api_error or text regex) | agent/agent_output.py | 8 | 0.4.x #8 | P4 | One "retry later" class |
| 57 | Parse the reset time from `resetsAt`, `limit reached\|epoch`, "resets 3pm", "resets Aug 8, 3:30pm" | agent/agent_output.py | 30 | 0.4.x #8, later forms | P4 | Keep `resetsAt` only; else backoff |
| 58 | Run file records night-flow's measured `wall_ms` | agent/agent_output.py | 10 | 0.7.9, #256 | drop | Report nicety |
| 59 | Usage limit: wait until reset + 1 min, no new ticket starts meanwhile; night stops if reset is too late/unknown; at most 3 waits per run | agent/agent_run.py | 35 | 0.4.x #8 | P4 | Generic backoff with a global pause; deadline from the night |
| 60 | Out of credit ("credit balance is too low") stops the night at once, no retry | agent/agent_run.py | 12 | 0.7.18, #241 FU | P4 | Covered if P4 has "same error on N tickets in a row = night stop"; else keep 3 lines |
| 61 | Any other `claude -p` failure: one retry after 60 s; second failure stops the ticket | agent/agent_run.py | 20 | 0.4.40, #183 FU | P4 | This *is* P4 |
| 62 | On the second failure, if `claude auth status` says signed out, stop the night | agent/agent_run.py | 10 | 0.4.40, #183 FU | P4 | Preflight + same-error-streak rule |
| 63 | Non-JSON output / null cost handled; `total_cost_usd` null logs $0 | agent/agent_run.py | 10 | 0.11.8, #484 L5 AU | plumbing | Parse defensively |
| 64 | Follow-ups handed in before each step and kept from each answer | agent/agent_run.step | 4 | 0.4.32, #118 | P2 | Part of the agent's own words |
| 65 | Ticket temp folder opened/closed; resumed night clears what a cut-off one left | agent/agent_run.py | 30 | 0.4.10, #109 RN | plumbing | Mechanics |
| 66 | Step pipeline: write brief → ask → tidy → shared checks → step verify | agent/agent_step.py | 20 | 0.9.0 refactor | plumbing | Mechanics |
| 67 | Shared check: test-writer lines broken → `tests-changed` stop | agent/agent_step.py (`checked`, `common_checks`) | 10 | 0.4.23, #134 | P1 fact | Becomes the one merge-time file fact |
| 68 | Status `test-wrong` → its own stop kind; status not in step's `done` set → stop of that step's kind with its message | agent/agent_step.py | 10 | 0.4.23; 0.10.17 #373 | P2 | done / question / blocked + own words |
| 69 | Checks compare with the branch head before a script-started rebase (`orig-head`) | agent/agent_step.py (`start_of`) | 6 | 0.9.16, #322 AU | plumbing | Needed while a rebase step exists |
| 70 | Read-only steps (reviews): undo tracked-file rewrites from their test runs (snapshots, lockfiles) | agent/agent_step.py (`undo_rewrites`) | 4 | 0.9.0 | plumbing | One `git checkout -- .` |
| 71 | A review that commits is a stop | agent/agent_step.py (`read_only`), night_review, ticket_review | 8 | 0.10.21 | drop | Just reset the review worktree after it (plumbing row 70) |
| 72 | A step that left tracked changes uncommitted stops as `no-change` | agent/agent_step.py (`uncommitted`) | 10 | 0.10.12, #373 | P1 fact | Report it; P2 decides: script can discard and judge by commits only |
| 73 | CI fix / night fix "done" must have commits | agent/agent_step.py (`committed_fix`) | 8 | 0.9.0 | P3 | No commit = CI stays red = GitHub won't merge |
| 74 | Brief handoff files; a `None` handoff deletes a stale leftover | agent/brief.py | 15 | 0.9.x (C6) | plumbing | Mechanics |
| 75 | Shared rules appended to every prompt: read `.night-flow/`, never fetch issues; repo rules; skip repo PR procedure | agent/brief.py NIGHT_RULES | 8 | 0.5.6, #208 | skill | Already prose; move into one shared skill include |
| 76 | Fast checks only, no servers (ports clash) unless an `Allowed check:` line | agent/brief.py | 6 | 0.11.2, #418 | skill | Prose |
| 77 | Can't run a needed check → `blocked`; `Owner check:` lines are the owner's, no stop | agent/brief.py | 4 | 0.11.12, #450 | skill | Prose |
| 78 | Run every check in the foreground; never end a turn with a background command | agent/brief.py | 4 | 0.11.1, #417 RP | skill | Prose (env var row 46 enforces) |
| 79 | Already-failing default-branch checks aren't yours | agent/brief.py `with_rules` | 6 | 0.7.17, #254 | skill | Prose + handoff file |
| 80 | Temp files in `$TMPDIR`; each `rm`/`kill` a command of its own, never chained to `git add/commit` | agent/brief.py | 4 | 0.4.10, #109 RN | skill | Prose |
| 81 | Out-of-scope work goes to `followUps`; `resolved` titles | agent/brief.py | 5 | 0.4.32 #118; 0.9.17 #320 | skill | Prose |
| 82 | `Docs:` / `Allowed check:` / `Owner check:` markers in prep's ticket notes | agent/brief.py | 4 | 0.11.2 #421 #418; 0.11.12 #450 | skill | Prep writes, agents read |
| 83 | A finding's `file:line` must be a real line, else the finding goes to no fix; only a pointer with `/` or a unique tracked name is a claim | agent/findings.py (`located`, `pointed`, `a_line`) | 50 | 0.9.17 #320 AU; 0.9.19 | drop | Judgement: the fix agent reads the finding and decides |
| 84 | Night fix: a finding is "fixed" only if a changed file matches the one named | agent/findings.py (`verified`, `fixed`) | 25 | 0.4.23, #136 D | drop | Report agent's words + changed-file list (P2) |
| 85 | Findings numbered into a handoff | agent/findings.py | 10 | 0.4.23 | plumbing | Mechanics |
| 86 | Build answer carries `partial` (PR says "Part of #N", issue stays open) | agent/steps/build.py | 3 | 0.7.16, #251 | P2 | Own words; flow reads it |
| 87 | Build answer carries a check record (command, exit, tail); review reads it instead of rerunning | agent/steps/build.py, ticket_review.checks_md | 25 | 0.11.3, #424 | P2 | Own words passed through; drop parsing/tail cut |
| 88 | Build answer carries `decisions` for the night PR | agent/steps/build.py | 8 | 0.11.7, #440 | P2 | Own words |
| 89 | No test writer (tests off / all by hand): handoff tells implementer why, plus "unit test each new helper" | agent/steps/build.py | 12 | 0.9.2 #321; #422 | skill | Prose in ticket skill |
| 90 | Seams handoff from the test writer's answer (create module/export by moving logic) | agent/steps/build.py, test_writer.seams | 20 | 0.11.9, #445 | skill | Pass the test writer's words through |
| 91 | Build done with no commit: accepted only if nothing uncommitted and every recorded check exits 0 | agent/steps/build.py (`verify`) | 15 | 0.12.4, #505 RN (test-only ticket; tests already passed; stopped as "no commits") | P2 | Believe done; facts after (rows 92, CI) decide |
| 92 | Ticket branch must have commits since its start and a non-empty diff before review | agent/steps/build.py (`changes`) | 10 | 0.9.16 #322 AU; 0.12.4 #505 | P3 | No diff = no PR GitHub will open; report that fact |
| 93 | CI fix brief: red check names + failing log handoff | agent/steps/ci_fix.py | 12 | 0.4.x | plumbing | Mechanics |
| 94 | Night fix done with no commits is OK when it left findings, still no test changes / nothing uncommitted | agent/steps/night_fix.py (`verify`) | 8 | 0.12.9, #512 RN (fix rightly made no change to an owner-protected threshold; recorded as failure, report said merge) | P2 | done + own words; "left to owner" = question |
| 95 | No-commit night fix must have left *every* finding, else stop | agent/steps/night_fix.py (`left_all`) | 12 | 0.12.9, #512 RN | drop | Judgement about the agent's accounting |
| 96 | Owner reason = each left finding's `why` + `danger`, cut to 300 chars | agent/steps/night_fix.py | 6 | 0.12.9, #512 | P2 | Own words |
| 97 | Night review told when `setup` failed, so it reviews by reading | agent/steps/night_review.py | 3 | 0.9.x | skill | One handoff line |
| 98 | Rebase tidy: abort a rebase the agent left unfinished | agent/steps/rebase.py | 8 | 0.9.16, #322 | plumbing | Mechanics |
| 99 | Rebase brief: branch, onto, conflicted files (script starts the rebase) | agent/steps/rebase.py | 8 | 0.9.16, #322 AU | plumbing | Mechanics |
| 100 | After a rebase agent, every branch commit is still there by subject (or its change is held) | agent/steps/rebase.py (`verify`) | 15 | 0.9.17 #320 AU; 0.11.14 #484 L12 | P1 fact | Cheap "subjects before ⊆ subjects after"; drop the held-change part |
| 101 | Review fix may commit nothing; a second review decides | agent/steps/review_fix.py | 3 | 0.9.x | P2 | Own words |
| 102 | Test-wrong loop: test writer gets one fix-mode try, `done` (fixed) or `test-right`; a second test-wrong stops | agent/steps/test_answer.py + flow | 20 | 0.10.17, #373 D | P2 | Or skill-driven; script only routes question → test writer once |
| 103 | Test-writer fix: `test-right` must not commit; a fix must commit, tests only, nothing uncommitted | agent/steps/test_answer.py (`verify`) | 25 | 0.10.12, #373 | P1 fact | Collapses into row 105 (test writer commits only tests) |
| 104 | Test writer `no-tests` is never believed (script skips it for all-by-hand tickets); committed + no-tests = tests-changed | agent/steps/test_writer.py | 15 | 0.9.2, #321 AU | P2 | It's a question with its own words |
| 105 | Test writer "done" must commit, and only test files | agent/steps/test_writer.py (`verify`) | 12 | 0.9.2, #321 AU (a stub/source edit became guarded and stopped the build) | P1 fact | Needed so file-level protection doesn't freeze a source file |
| 106 | Ticket review brief: diff, stale docs, partial claim, red flags, check record, second-look findings | agent/steps/ticket_review.py | 20 | 0.7.19, 0.9.17, 0.11.3 | plumbing | Shrinks to diff + findings once rows 21-29 go to skill |
| 107 | Red flags read against the night start tag (earlier-tonight tests worded differently) | agent/steps/ticket_review.py (`flags`) | 6 | 0.11.6, #437 RN | skill | Goes with red flags |
| 108 | Guard holds only in a night: `NIGHT_FLOW_RUN` set or cwd under `~/.night-flow/*/*/wt/` | hooks/guard.py | 15 | 0.4.34, #122 | plumbing | Leaves the owner's own sessions alone |
| 109 | Block every `git push` for night agents | hooks/guard.py | 4 | 0.11.8, #469 AU (prefix deny let `git -C . push`, `env git push`, `bash -c` through) | plumbing | Keep: GitHub can't tell an agent push from the script's (same token) |
| 110 | Block `gh pr merge` | hooks/guard.py | 2 | 0.4.x; 0.11.8 #469 | P3 | Required checks/rulesets decide merges; still cheap to keep |
| 111 | Block `git stash` except `list`/`show` (one stack for all worktrees) | hooks/guard.py | 10 | 0.11.8 #453 RN (agent did stash push/apply/drop while parallel worktrees ran); 0.12.7 #513 | plumbing | Keep: real cross-ticket corruption, nothing else catches it |
| 112 | Block `git reset --hard` | hooks/guard.py | 2 | 0.4.x (#122 list) | drop | Worktree is disposable; script judges by commits |
| 113 | Block merging/pulling the default branch into a branch | hooks/guard.py | 10 | 0.4.x; 0.4.42 #185 FU | skill | Rebase skill says rebase; CI/review catch the rest |
| 114 | Shell lexer: words only where a command starts; wrappers (env, sudo, timeout, xargs...), VAR=, keywords, `$(...)`, backticks, `eval`, `sh -c`, heredocs fed/piped to a shell, `find -exec`, redirects; depth 8 | hooks/guard.py | 210 | 0.11.8, #469 AU | plumbing | Simplify: conservative token scan (`git` ... `push`/`stash`) anywhere; false positives cost a retry, not a night |
| 115 | Default branch from `origin/HEAD`, else main + master | hooks/guard.py | 10 | 0.4.42, #185 FU | plumbing | Needed by rows 113, 116 |
| 116 | In a prep session (owner's own `/night-flow:prep` message in transcript), block a push to the default branch | hooks/guard.py (prep_reason, in_prep, pushes_to, refspec parse) | 100 | 0.4.7 | P3 | A ruleset on the default branch does it; out of the night script anyway |
| 117 | Hook registration: guard + now, 10 s timeout each | hooks/hooks.json | 14 | 0.4.x / 0.11.4 | plumbing | Drop the `now` entry |

Row count: 117.


### A.4 report/, folder/ and the basics


#### bin/night-flow, __init__.py

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Launcher puts its own folder on sys.path, then runs cli.main | bin/night-flow | 1-13 | v0.1 | plumbing | entry point |
| Every module re-exported as `nf.<name>` so tests can patch anything | __init__.py | 1-122 | 0.4.26 package split (#160) | drop | it is a test seam, not behaviour; a 1.5k script needs about 8 modules and direct imports |

#### core.py (379 lines: constants)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Default settings: model, maxBudgetUsd 5, maxFixTries 2, requiredChecks None, setup "", envFiles [] | core.py | 13-22 | v0.1 to 0.11.1 (#419) | plumbing | keep model, budget, setup; see the settings rows |
| `requiredChecks` None means every Actions check plus the ruleset's | core.py | 18 | 0.4.24 | P3 | GitHub's required checks and rulesets decide; the script should not pick checks |
| `envFiles` empty by default; git-ignored files copied into each worktree | core.py | 21 | 0.11.1 #419 (env files copied by default) | plumbing | one line; keep it opt-in |
| Night label `night-flow:tonight` | core.py | 25 | 0.6.7 #228 | plumbing | the queue selector |
| NightOf tuple: repo, date, base, default, cap, cfg, sources, methods | core.py | 32 | 0.9.x | plumbing | simplify to a dict |
| CAP 3 tickets at once; `--cap N` changes it | core.py | 34 | 0.7.12 #263 (cap setting cut) | plumbing | keep the flag |
| DROPPED: `testWriter` refused, with what to do instead | core.py | 38 | 0.5.7 #204 | drop | old configs are long gone; an unknown key can simply be ignored or rejected generically |
| DROPPED: `maxTicketFixes` | core.py | 40 | 0.5.7 #204 | drop | same |
| DROPPED: `models` | core.py | 41 | 0.5.7 #204 | drop | same |
| DROPPED: `assetsBranch` | core.py | 43 | 0.6.0 #197 | drop | same |
| DROPPED: `calmCheck`, `calmWaitMinutes` | core.py | 44-45 | 0.6.0 #197 | drop | same |
| DROPPED: `gates` ("put the check in CI") | core.py | 46 | 0.7.8 #262 | drop | P3 in prose: README says CI decides |
| DROPPED: `attribution` | core.py | 47 | 0.7.12 #263 | drop | same |
| DROPPED: `label` | core.py | 48 | 0.7.12 #263 | drop | same |
| DROPPED: `portEnv` | core.py | 49 | 0.7.12 #263 | drop | same |
| DROPPED: `ticketReview` | core.py | 50 | 0.7.12 #263 | drop | same |
| DROPPED: `copyFiles` (renamed `envFiles`) | core.py | 51 | 0.11.1 #419 | drop | same |
| DROPPED: `deadline` | core.py | 52 | 0.7.12 #263 | drop | same |
| DROPPED: `cap` as a setting | core.py | 54 | 0.7.14 #264 | drop | same |
| `.night-flow.json` in the repo is no longer read (warning) | core.py | 59 | 0.5.4 #203 | drop | a one-time migration, now over |
| `~/.night-flow/config.json` laptop-wide file no longer read (warning) | core.py | 65 | 0.5.4 #203 | drop | same |
| Settings live in `~/.night-flow/<owner>-<repo>/config.json` | core.py | 62-68 | 0.5.4 #203 | plumbing | one settings file |
| Every post ends with the attribution line | core.py | 71 | 0.4.31 #119 | plumbing | one constant |
| A Python worktree gets its own `.venv` | core.py | 74 | 0.4.28 #116 | skill | prep or setup text can say how to install; see the lockfile rows |
| Lockfile table: pnpm, npm, yarn, uv, poetry, requirements, pyproject, each with its install | core.py | 77-92 | 0.4.28 #116, 0.10.7 #360 | skill | prep proposes `setup` once and the owner confirms it; the script runs `setup` as given |
| Merge-method order: rebase, squash, merge, first one allowed | core.py | 95 | 0.4.x | P3 | GitHub's allowed method; try the methods in order, and a refusal is its answer |
| `test-wrong` answer status (agent says a test contradicts the ticket) | core.py | 99-105 | 0.4.23 #144 | P2 | becomes `blocked` plus the agent's words |
| STATUS_SCHEMA: done, question, blocked, test-wrong + message | core.py | 102-120 | 0.4.x | P2 | the one stop shape is this schema minus test-wrong |
| Answer `followUps` [{title, why}] | core.py | 107-115 | 0.4.32 #118 | skill | agents can list follow-ups in prose; the morning skill files them |
| Answer `resolved` (titles of earlier follow-ups fixed) | core.py | 116-117 | 0.7.13 #249 | drop | a dedup feature on top of follow-ups; the morning skill can judge |
| REVIEW_SCHEMA findings[] | core.py | 133 | 0.4.x | P2 | a review is an agent; its findings are its words |
| Review `partial`: confirmed/rejected answer to the build's partial claim | core.py | 135 | 0.9.19 #320 | P1 fact | judgement; the review says so in prose; the issue stays open if the PR body says "Part of" |
| Review `redFlags` [{flag, why}] the script listed | core.py | 154 | 0.11.3 #420 | skill | the review skill looks for lowered bars itself |
| NIGHT_REVIEW_SCHEMA `covered` [{what, proof file:line}] | core.py | 162-164 | 0.7.21 #260 | skill | proof-of-coverage is judgement; skill text demands file:line |
| FIX_SCHEMA left/fixed/checks/danger, rendered into the PR body | core.py | 167-172 | 0.4.11 #108 | skill | the fix agent writes its PR body itself |
| POLL 30 s, env `NIGHT_FLOW_POLL` | core.py | 175 | v0.1 | plumbing | the CI poll interval |
| Stop label `night-flow:stopped` | core.py | 178 | 0.6.7 #228 | plumbing | the one GitHub mark for "needs the owner" |
| Old stop label `night-flow-stopped`: a night moves issues off it | core.py | 179 | 0.6.7 #228 | drop | migration done |
| `night-flow:solo` label | core.py | 182 | 0.4.11 | drop | a scheduling special case; cap 1 or prep's order covers it |
| `night-flow:model-sonnet` label | core.py | 185 | 0.4.0 #62 | drop | a per-ticket model switch; one model per night |
| `night-flow:tests-off` label | core.py | 188 | 0.4.0 #62 | P2 | the test writer can answer blocked/done with no tests; prep's notes say why |
| CI_TIMEOUT 3600 s | core.py | 194 | 0.4.x | P4 | a wait is an outside call; time out, then stop that ticket |
| GREEN_POLLS 2 green polls in a row before merging | core.py | 197 | 0.4.43 #196 | P3 | GitHub refuses a merge that isn't mergeable; just call merge |
| MERGE_TRIES 3 refused merges per head | core.py | 200 | 0.4.43 #196 | P4 | the general retry |
| SLOW_CALL 60 s (a gh call that waited out a rate limit) | core.py | 203 | 0.11.8 | P4 | same |
| NO_CI_WAIT 5 min with no check at all | core.py | 206 | 0.7.8 #262 | P3 | a ruleset with required checks blocks a PR with none; check once at start |
| STALL_LIMIT 12 min with checks done and nothing changing | core.py | 209 | 0.11.x | P4 | the CI wait's own timeout covers it |
| TRUSTED comment authors: OWNER, MEMBER, COLLABORATOR | core.py | 212 | 0.4.x | P1 fact | GitHub's author association is a fact; keep the one line |
| HANDOFF: 25 named files in `.night-flow/` of each worktree | core.py | 219-246 | 0.4.x to 0.12.x | skill | most are per-rule handoffs (red-flags, stale-docs, changed-tests, partial, seams...); keep ticket, notes, diff and ci-log, and let skills read git |
| MAX_BODY 30,000 characters of pr.md in a PR body (gh argv limit) | core.py | 256 | 0.4.0 #54 | plumbing | pass the body by `--body-file` and the argv limit goes; keep one cut at GitHub's 65,536 |
| NOTES_MARKER `## night-flow notes` on the spec issue | core.py | 259 | 0.7.x | plumbing | how agents find prep's notes |
| HEARTBEAT 240 s plain "doing" lines | core.py | 262 | 0.3.0 #17 | plumbing | one status line per event replaces it |
| VIEW_EVERY 0.25 s live-view redraw | core.py | 265 | 0.4.6 #83 | drop | no live view |
| QUEUE_LIMIT 500 tickets read | core.py | 268 | 0.4.3 #14 | plumbing | the gh `--limit` |
| Field lists QUEUE/READY/TICKET/SPEC_FIELDS | core.py | 272-282 | 0.4.x, 0.12.3 #507 | plumbing | gh fields |
| READY reads `parent`; a spec line in the body only without one | core.py | 275 | 0.12.3 #507 | P1 fact | GitHub's parent link is the fact; drop the body-parsing fallback |
| ISSUE_POLL 300 s for new issues and queue re-reads | core.py | 285 | 0.4.25 | plumbing | one constant |
| GH_TRIES 3, GH_BACKOFF 5 s doubled | core.py | 288-291 | 0.7.20 #237 | P4 | this is P4 itself; keep as the one rule |
| LIMIT_WAITS 5 rate-limit waits before the night stops | core.py | 294 | 0.4.0 #58 | P4 | rate limit = a failed call, retried with backoff |
| USAGE_WAITS 3 usage-limit waits per agent run | core.py | 297 | 0.7.x | P4 | same, for claude |
| SECONDARY_WAIT 60 s, RETRY_AFTER regex for secondary limits | core.py | 300-302 | 0.11.8 #483 | P4 | honour Retry-After inside the one backoff |
| MAX_WAIT 5 h for a limit reset | core.py | 305 | 0.4.x | P4 | a cap on the backoff |
| USAGE_MARGIN 1 min after a usage reset | core.py | 308 | 0.7.x | P4 | same |
| USAGE_LIMIT regex of Claude Code's limit wordings | core.py | 312-315 | 0.7.x | P4 | still needed to know it's a wait, not a failure; one regex in the retry |
| NO_CREDIT: no API credit stops the night, not each ticket | core.py | 318 | 0.7.18 #241 | P4 | needs "this failure is global": keep as the one night-stop case with signed-out |
| MONTHS (reset-time parsing) | core.py | 321 | 0.7.x | P4 | part of the usage wait |
| RATE_LIMITED regex | core.py | 324 | 0.4.0 #58 | P4 | same |
| ISSUE_GONE: "Could not resolve to an issue" is GitHub's answer, not the network's | core.py | 328 | 0.11.10 #486, 0.12.3 #507 | P4 | a non-transient error stops its ticket; no own regex if TRANSIENT is narrow |
| SIGNED_OUT: gh 401 stops the night | core.py | 331 | 0.4.x | P4 | one global-failure case |
| METHOD_REFUSED regex: try the next merge method | core.py | 335-337 | 0.4.x | P3 | GitHub refuses; try the next |
| MOVED: "base branch was modified" means poll again | core.py | 341 | 0.4.43 #196 | P4 | a retry |
| TRANSIENT network regex (DNS, reset, 5xx, EOF, "something went wrong") | core.py | 348-356 | 0.7.20 #237, 0.11.9 #447 | P4 | the retry classifier; keep one regex |
| OUTAGE_PAUSES 30..600 s, OUTAGE_LIMIT 1 h, GitHub-down wait | core.py | 359-360 | 0.11.8/0.11.9 #447 | P4 | backoff with a cap |
| OUTAGE_OWN 900 s: a call fails as its own only if others pass | core.py | 363 | 0.11.8 #468 | P4 | P4 says a failure stops only its ticket; no class tracking |
| NETWORK_GIT: fetch, push, ls-remote get retries | core.py | 366 | 0.7.20 #237 | P4 | same retry |
| `_night` key in results.json for the night itself | core.py | 369 | 0.4.20 | plumbing | goes into the event log |
| `night-start-<date>` tag at the night's start; fetch only these tags | core.py | 373-379 | 0.10.15 #387 | P1 fact | the base for the review diff; or record the base SHA in the log |

#### text.py (87 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| `clip`: keep the end of a text, at most 300 characters, cut at a word, "…" first | text.py | 7-17 | 0.4.43 #196 | plumbing | one cut helper |
| `names`, `run_ids` of checks | text.py | 20-27 | 0.4.x | plumbing | CI helpers |
| `elapsed`: "40 s", "9 min", "1 h 5 min" | text.py | 30-37 | 0.3.0 | plumbing | presentation helper |
| `who`: "#3", "night", "queue" | text.py | 40-42 | 0.9.x | plumbing | same |
| Step names: run "build" shown as "code agent", "tests" as "test agent"; old kind "review" mapped by ticket | text.py | 45-55 | 0.11.4 #425 | drop | name the steps right once; the old "review" back-compat goes |
| `whose`: no "night night review agent" | text.py | 58-62 | 0.11.4 | drop | follows from naming |
| `usd`: a cost that isn't a number counts as 0 | text.py | 65-67 | 0.4.3 #14 review | plumbing | defensive read of claude's JSON |
| `pr_number`, `pr_repo` from a URL | text.py | 70-76 | 0.4.x | plumbing | |
| `cut`: one line, at most 160 characters | text.py | 79-81 | 0.4.x | plumbing | merge with `clip` |
| `stopped_once`: no "stopped: stopped:" | text.py | 84-87 | 0.12.6 #504 | P2 | the agent's own words go out unchanged; no composed prefixes |

#### process.py (335 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| One local git command at a time (worktrees share refs) | process.py | 17 | 0.4.x | plumbing | real git limit |
| Network git has its own lock so a GitHub wait blocks no local git | process.py | 18-20 | 0.11.10 #464 | plumbing | small, real |
| CALL_LIMIT 10 min per gh/git call, then kill the group | process.py | 21, 90-123 | 0.11.10 #464 | P4 | a timeout is a failed call |
| No prompts: CI=1, GIT_TERMINAL_PROMPT=0 | process.py | 23 | 0.11.10 #464 | plumbing | one env dict |
| GIT_PINNED: no colour, a/ b/ prefixes, no quoted paths, no signatures | process.py | 27-37 | 0.11.14 #474 | plumbing | the script parses git output; keep, or parse less (`-z`, `--porcelain`) |
| `--no-ext-diff --no-textconv` on diff commands | process.py | 40-47 | 0.11.14 #474 | plumbing | same |
| Ctrl+C on a child (exit -SIGINT or 130) raises Stopped, not a ticket failure | process.py | 60-61 | 0.4.20 | plumbing | needed for clean resume |
| Each call in its own process group; stop_calls() sends SIGINT to all | process.py | 65-87 | 0.11.13 | plumbing | Ctrl+C must reach children |
| Output decoded with bad bytes replaced | process.py | 103-104 | 0.11.10 #466 | plumbing | one argument |
| Killed call: read what is left for 5 s, then give up | process.py | 126-134, 166 | 0.11.13 | plumbing | a server left holding the pipe |
| ssh told `batchmode=yes`; reads GIT_SSH_COMMAND, GIT_SSH, core.sshCommand | process.py | 137-147 | 0.11.10 #464 | drop | CALL_LIMIT already ends a hung prompt; GIT_SSH_COMMAND with BatchMode is one line if kept |
| PuTTY variants take no `-o`; GIT_SSH_VARIANT respected | process.py | 150-162 | 0.11.13 | drop | an edge of the edge above |
| `setup` command: shell, no stdin, 30 min limit, killed on Ctrl+C | process.py | 165-215 | 0.6.3 #223 | P4 | an outside call with a timeout; keep the runner, drop the special wording |
| `retrying`: GH_TRIES with doubling backoff, one log line per retry | process.py | 228-242 | 0.7.20 #237 | P4 | the one failure rule |
| `online`: gh, or git fetch/push/ls-remote | process.py | 245-247 | 0.7.20 | P4 | decides what gets retries |
| Failed-command message: only tool and subcommand, at most 300 characters, never an argument value | process.py | 250-271 | 0.11.10 #449 | plumbing | stops PR bodies flooding the log; one small function |
| gh signed out: NightStop "run gh auth login" | process.py | 274-277 | 0.4.x | P4 | the one global-failure case |
| NetworkError / GitHubError / CommandFailed split | process.py | 272-278 | 0.11.9 #447 | P4 | one error type plus "retryable?" |
| `run` raises, `try_run` returns, a single string goes through the shell | process.py | 281-303 | v0.1 | plumbing | |
| `too_late`: a limit reset more than 5 h away ends the night | process.py | 311-315 | 0.4.x | P4 | the backoff cap |
| now()/clock()/pause()/Clock as fakeable seams | process.py | 306-335 | 0.4.x | plumbing | tests need a clock |

#### settings.py (348 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Dropped key gives "no longer a setting: <instead>. Remove it with config set K null" | settings.py | 30-42 | 0.6.0 #197 | drop | with DROPPED gone |
| `model` must be a non-empty string | settings.py | 43-44 | 0.2.0 #18 | plumbing | one type check |
| `maxBudgetUsd` a number > 0 | settings.py | 45-47 | 0.2.0 | plumbing | |
| `maxFixTries` a whole number >= 0, and not a bool | settings.py | 48-50 | 0.2.0 #18 | P2 | fix tries end when the agent says blocked; a budget per ticket is enough |
| `requiredChecks` list of names or null | settings.py | 51-55 | 0.4.x | P3 | drop the setting; GitHub's rules say what is required |
| `setup` must be a string | settings.py | 56-57 | 0.4.x | plumbing | |
| `envFiles` paths stay inside the repo (no absolute, no `..`) | settings.py | 58-71 | 0.11.1 #419 | plumbing | a real safety line |
| Config file: missing or empty is {}; not JSON or not an object exits with one line | settings.py | 74-84 | 0.5.4 | plumbing | |
| Repo folder `~/.night-flow/<owner>-<repo>` | settings.py | 87-89 | 0.5.4 #203 | plumbing | |
| First lockfile of each kind (Node, Python) per folder, in table order | settings.py | 103-115 | 0.10.7 #360 | skill | prep proposes `setup` |
| `setup` guessed from the root's first lockfile | settings.py | 118-122, 219-221 | 0.4.28 #116 | skill | prep writes it into config; the script does not guess |
| requirements*.txt: all into one pip install | settings.py | 125-135 | 0.6.1 #224 | skill | same |
| Lockfiles below the root listed for a monorepo setup, git's `*` filtered | settings.py | 138-157 | 0.9.11 #294 | skill | prep can run `git ls-files` itself |
| Other root lockfiles listed by `config` | settings.py | 160-171 | 0.10.5, 0.10.7 #360 | skill | same |
| Add pytest when a tests folder and a Python config or test files exist | settings.py | 174-181 | 0.4.39 #181, 0.6.1 #224, 0.7.24 #240 | skill | install detail; prep's job |
| pyproject: use `.[dev]` extra if it exists, else add pytest | settings.py | 184-191 | 0.4.39 #181 | skill | same |
| Warn on `.night-flow.json` and the laptop config | settings.py | 199-208 | 0.5.4 #203 | drop | migration over |
| Layers: default < detected (ruleset, lockfile) < per-repo; sources recorded per key | settings.py | 211-236 | 0.5.4 #203 | plumbing | becomes default < file; no detected layer |
| An unknown key is silently ignored | settings.py | 230 | 0.5.4 | plumbing | keep, or warn |
| requiredChecks from every layer are joined (ruleset + per-repo) | settings.py | 239-249 | 0.4.x | P3 | GitHub refuses the merge without them anyway |
| `config` prints every setting with value and source | settings.py | 252-260 | 0.5.4 | plumbing | shorter with no sources |
| Board header line of non-default settings | settings.py | 263-274 | 0.4.9 | drop | no board |
| `config set K V`: JSON or plain string, null removes, unknown key exits | settings.py | 277-301 | 0.4.x | plumbing | ~15 lines |
| model-sonnet label puts a ticket's test writer and implementer on Sonnet | settings.py | 304-307 | 0.4.0 #62 | drop | one model per night |
| Unknown `night-flow:` labels listed (a typo) | settings.py | 310-313 | 0.4.0 #62 | drop | goes with the per-ticket labels |
| Night's labels to take off tickets at the end (tonight, lane:, night-flow:), not the stop label | settings.py | 316-323 | 0.4.22 | drop | one label (tonight) to remove; lanes are prep's |
| Delete a repo label only if night-flow made it (lane:* needs prep's description mark) | settings.py | 326-336 | 0.4.22 | drop | with no lanes and no per-ticket labels, nothing to delete |
| Ticket setup record (test model or None, build model) for results and report | settings.py | 339-348 | 0.4.0 #62 | drop | one model per night |

#### cli.py (394 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Usage text: setup, start, check, config, cost, review, report, clean | cli.py | 1-23 | v0.1 onward | plumbing | shorter list |
| One `gh repo view` reads name, default branch and allowed merge methods | cli.py | 69-71, 90 | 0.4.27 #112 | P1 fact | GitHub facts |
| A second start while the latest night still runs exits (pid check) | cli.py | 93-97 | 0.10.12 #384 | P1 fact | a live pid is a fact; keep |
| `--resume` with no cut-off night exits | cli.py | 100-103 | 0.4.20 | plumbing | resume rule |
| A new start first deletes reviewed nights beyond the last 5, and says which | cli.py | 104-108 | 0.5.9 #207 | drop | the owner deletes folders; or keep N=5 in 3 lines |
| A new start after a cut-off night says `--resume` exists, then starts fresh | cli.py | 110-115 | 0.4.20 | plumbing | one line |
| Night id from today's date, unique per repo | cli.py | 109 | 0.4.20 | plumbing | |
| Settings read with the ruleset's checks for `night/<date>` | cli.py | 116-118 | 0.4.x | P3 | GitHub enforces them |
| Default branch from GitHub; exits if GitHub doesn't say | cli.py | 123-132 | 0.4.27 #112 | P1 fact | |
| `setup` writes ~/.local/bin/night-flow; refuses to overwrite a file that isn't its own | cli.py | 135-193 | 0.3.0 #16 | plumbing | install helper; could move to a skill or README |
| Launcher runs the newest version folder in the plugin cache | cli.py | 141-163 | 0.3.0 #16 | plumbing | updates need no setup |
| Setup says ~/.local/bin isn't on PATH, and to use the full path in an old terminal | cli.py | 182-192 | 0.9.14 #296 | skill | README text |
| Mac: `caffeinate -i -w <pid>` keeps the machine awake | cli.py | 196-202 | 0.3.0 #16 | plumbing | 5 lines, real need |
| SIGHUP (terminal closed, SSH dropped) stops the night as Ctrl+C does; output to /dev/null; nohup respected | cli.py | 205-228 | 0.12.2 #499 | plumbing | needed or agents are orphaned; keep, shorter |
| Ctrl+C before a night starts prints "Stopped by you.", exit 130 | cli.py | 231-236 | 0.3.0 #17 | plumbing | |
| `start` args: only `--cap N` (N >= 1) and `--resume` | cli.py | 239-250 | 0.4.9 | plumbing | |
| `config` / `config set`, warns on ignored files | cli.py | 253-275 | 0.5.4 #203 | plumbing | drop the warnings |
| `check`: preflight STOP/WARNING lines, exit 1 on a stop, "ready" line | cli.py | 278-298 | 0.4.27 #112, 0.9.3 #327 | P3 | most checks are GitHub's (CI on night/**, rulesets); keep a short check that gh and claude work |
| `cost`: last 3 finished nights, total cost and ticket count; no estimate with none | cli.py | 301-310, 342-348 | 0.7.14 #264, 0.11.2 #423 | skill | prep can sum costs from the event logs |
| `review [night]`: nothing merged means no agent runs | cli.py | 351-369 | 0.9.12 #292 | P1 fact | an empty diff is a git fact |
| `review` of a cleaned night (no results.json) reviews as before | cli.py | 354, 357 | 0.9.12 | drop | back-compat for cleaned nights |
| `report [night]`: prints "cut off" line, the report, and writes the page | cli.py | 372-382 | 0.4.20, 0.4.33 #110 | skill | `cat report.md`, or the morning skill |
| `clean [night]`: delete a finished night's files but its report | cli.py | 334-339 | 0.4.20 | drop | rm -rf; the owner or the morning skill |
| Commands other than setup need a git repo ("not a git repo" message) | cli.py | 321 | 0.3.0 #17 | plumbing | |

#### folder/night_folder.py (274 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Night folder layout: night.log, results.json, snapshot.json, review.md, fix.json, follow-ups.json, already-failing.{md,json}, report.{md,html}, morning*.md, images/, runs/, wt/, tmp/ | night_folder.py | 13-28 | 0.9.5 consolidation | plumbing | shrink to events.jsonl, report.md, runs/, wt/ |
| RAW: files the page links as they are | night_folder.py | 31 | 0.4.33 #110 | drop | no page |
| KEPT: what `clean` keeps (report, page, images, morning notes) | night_folder.py | 34 | 0.4.33 #110 | drop | no `clean` |
| Run file name `<ticket>-<kind>-<HHMMSS>.json` | night_folder.py | 39, 94-95 | 0.4.3 #14 | plumbing | keep, or put run results into the event log |
| Write whole: temp file, fsync, rename; 0644 mode | night_folder.py | 42-62 | 0.10.9 #367 | plumbing | needed for any rewritten JSON; an append-only log needs less |
| Kept work file sits beside the nights, so cleaning never loses it | night_folder.py | 110-112 | 0.11.8 #482 | drop | with no kept-work feature (see kept_work.py) |
| Drop an earlier start's report and page when a night resumes | night_folder.py | 126-130 | 0.4.20 | plumbing | resume rule; regenerate the report at the end anyway |
| started() = snapshot exists; finished() = report.md exists | night_folder.py | 157-163 | 0.4.20 | plumbing | becomes "night started / night ended" events |
| read_snapshot never fails (missing = empty) for the report | night_folder.py | 174-176 | 0.4.20 | drop | back-compat for cleaned nights |
| strict_snapshot: missing or unreadable stops the night before any ticket | night_folder.py | 178-185 | 0.9.x review fixes | plumbing | the queue is part of the resume state |
| review.md for a stopped review: "<note>Review stopped: <why>" | night_folder.py | 193-195 | 0.9.5, 0.12.6 #504 | P2 | a review event with its stop words |
| fix.json read/write/drop | night_folder.py | 197-205 | 0.4.11 #108 | P2 | a fix event |
| Already-failing note for agents (none: no file) and check names recorded once, at open | night_folder.py | 207-225 | 0.4.39 #181, 0.9.16 #322 | P3 | red CI on the base branch is GitHub's state; agents read CI; drop the baseline machinery |
| follow-ups.json append | night_folder.py | 227-233 | 0.4.32 #118 | skill | follow-ups as agent words in the event log |
| A "pending" resolved follow-up becomes resolved when its PR merges | night_folder.py | 235-243 | 0.9.17 #320 | drop | |
| A cut-off run's pending resolutions are dropped | night_folder.py | 245-251 | 0.9.19 #320 | drop | |
| read_runs: a run file that isn't a JSON object reads as {} (claude's stderr) | night_folder.py | 254-270 | 0.4.3 #14 | plumbing | defensive read |
| A run file name without its time: `<ticket>-<kind>` | night_folder.py | 265-268 | 0.4.x | drop | back-compat |

#### folder/night_log.py (170 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Machine-read log lines each have their own writer so the text stays as past nights have it | night_log.py | 12-22 | 0.9.5 | drop | a JSONL log needs no text contract |
| `start #n title [labels]` | night_log.py | 24-26 | 0.4.x | plumbing | event "start" |
| `#n merged` | night_log.py | 28-29 | 0.4.x | plumbing | event "merged" |
| `TICKET STOPPED: #n reason`, tagged by kind | night_log.py | 31-33 | 0.4.18 | P2 | event "stop" with status and the agent's words, no kind |
| `NIGHT STOPPED: reason`, tagged by kind | night_log.py | 35-37 | 0.4.18 | P2 | same |
| `#n <run> run started` / `#n <run> run: $x` | night_log.py | 39-44 | 0.4.33 #110 | plumbing | events "run start/end" with cost |
| `reviewing <base> (N merged tickets)`, `fixing N findings on <branch>`, `review fix merged`, `review fix left to the owner: why` | night_log.py | 46-57 | 0.4.x, 0.12.9 #512 | P2 | review and fix events |
| Heartbeat "doing" line `#3 waiting for CI on PR 7 (5 min)`, no "night night" | night_log.py | 60-68 | 0.9.5 | drop | with the timeline |
| Start-line labels parsed only if they are lane:/solo, else part of the title | night_log.py | 78-89 | 0.11.10 #484 L2 | drop | text-parsing bug fix; JSON fields avoid it |
| event(): regex back from text to start/merged/stop/night-stop | night_log.py | 84-98 | 0.9.5 | drop | JSON |
| stop_line: the first log line of a ticket's or night's stop (for gap evidence) | night_log.py | 101-110 | 0.3.0 #17 | drop | with gaps |
| Log line `HH:MM:SS [kind] msg` | night_log.py | 118-128 | 0.4.18 | plumbing | ISO time in JSON instead |
| Untimed text (a traceback) appended to the line before | night_log.py | 131-134, 150-153 | 0.4.3 #14 review | plumbing | a traceback goes in its event's field |
| Past midnight the seconds go on growing (day rolls when time jumps back > 12 h) | night_log.py | 155-157 | 0.4.3 #14 | drop | ISO timestamps |
| labels_of: each ticket's labels from its start line, for the page | night_log.py | 163-170 | 0.4.33 #110 | drop | no page |

#### folder/tickets.py (186 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| "stopped by you" (Ctrl+C) and "stopped: the terminal closed" (SIGHUP) are terminal stops; --resume reruns them | tickets.py | 11-14 | 0.4.20, 0.12.6 #504 | plumbing | resume needs "cut off" vs "stopped"; one status `cut_off`, not reason strings |
| Status fields set only by a transition; note() refuses them | tickets.py | 17, 98-104 | 0.4.20 | plumbing | small invariant; an event log gives it for free |
| results.json written whole after every change, under the night's lock | tickets.py | 20-39 | 0.4.20 | plumbing | append-only events replace it |
| Any ticket running again clears `endDone` (end chores due again) | tickets.py | 49-50 | 0.12.6 #504 | drop | redo the end; its chores are idempotent on GitHub (P1/P3) |
| start: recorded before anything on GitHub, so a crash leaves a trace | tickets.py | 55-59 | 0.4.20 | plumbing | write the event first |
| First final status wins; a later stop or merge changes nothing and returns False | tickets.py | 41-52, 185-186 | 0.4.20 | plumbing | guards double comments; keep |
| merged(cut_off): a resumed night may mark merged a ticket Ctrl+C stopped | tickets.py | 61-69 | 0.4.20, 0.12.6 #504 | P1 fact | GitHub's PR state is the fact; read it on resume |
| again: a ticket stopped for an outside reason runs again, record kept | tickets.py | 77-85 | 0.11.8/0.11.9 #447 | P4 | retry belongs in the call, not as a second ticket run |
| forget: a cut-off ticket goes back to the queue | tickets.py | 91-95 | 0.4.20 | plumbing | resume rule |
| stop_night appends {text, kind} to `_night.stops` | tickets.py | 111-116 | 0.11.10 #449 | P2 | night stop event, no kind |
| end_done/ended: each end chore recorded so --resume skips finished ones | tickets.py | 118-134 | 0.12.6 #504 | drop | redo the end; costly part is only the review, and "review event exists for this head SHA" is a fact |
| cut_off(): running, or stopped by Ctrl+C or a hang-up; any other stop stays for a person | tickets.py | 152-160 | 0.4.20 | plumbing | resume rule |
| any_stop(): exit code 1 after any stop, this start or an earlier one | tickets.py | 162-164 | 0.4.20 | plumbing | |
| Old results.json: night stops as plain strings with a `kinds` map keyed by text | tickets.py | 167-176 | 0.11.10 #449 | drop | back-compat reader |
| An unknown stop kind reads as the catch-all STOP | tickets.py | 179-182 | 0.11.10 | drop | no kinds |

#### folder/follow_ups.py (78 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Malformed follow-ups give none and never stop a ticket; title cut 120, why 300 | follow_ups.py | 8-18 | 0.4.32 #118 | skill | agents list them in prose |
| Dedup by title, ignoring case, spaces and end punctuation | follow_ups.py | 21-23, 26-42 | 0.7.13 #249 | skill | the morning skill dedups |
| A follow-up a later run resolved is left out, once that run's PR merged | follow_ups.py | 26-42 | 0.7.13 #249, 0.9.17 #320 | drop | |
| Follow-up line "title (#3, the night review): why" | follow_ups.py | 51-54 | 0.4.32 #118 | skill | |
| Before each run, open follow-ups written into the worktree for the agent | follow_ups.py | 57-67 | 0.8.5, #249 | drop | |
| Field stays "role", as older nights' follow-ups.json have it | follow_ups.py | 70-78 | 0.4.32 / renamed 0.9.x | drop | back-compat |

#### folder/kept_work.py (40 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Kept work: a stopped-for-outside-reason ticket's green PR or branch kept for the next night, in a file beside the nights | kept_work.py | 1-40 | 0.11.9 #448, 0.11.8 #482 | P1 fact | an open PR or a branch on GitHub IS the kept work; the next night reads it from GitHub, no file |
| Unreadable kept-work file reads as {} | kept_work.py | 35-40 | 0.11.8 #482 | drop | |

#### folder/night_files.py (35 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Read a night whole: results (`_night` apart), snapshot, runs, log, spans, fix, review, follow-ups | night_files.py | 13-35 | 0.9.20 #351 | plumbing | becomes "read events.jsonl" (5 lines) |

#### folder/timeline.py (62 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Each ticket's time from its last start to its merge or stop | timeline.py | 9-18 | 0.4.3 #14 | plumbing | from event timestamps, 3 lines |
| Times from night.log, never a run file's `duration_ms` | timeline.py | 35-39 | 0.4.33 #110 | plumbing | event timestamps |
| A run without a `run started` line (pre-0.4.33) starts at the ticket's previous line | timeline.py | 57-58 | 0.4.33 | drop | back-compat |
| A wait runs from its first "waiting for" line to the ticket's next line; CI wait vs slot wait | timeline.py | 46-51 | 0.4.33 #110 | drop | with the timeline |
| "agent running (" heartbeat lines don't move a ticket's last time | timeline.py | 60-61 | 0.4.33 | drop | |

#### report/report.py (315 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Next step after a stop: terminal stop says `start --resume`; kept work names PR/branch; cleaned says next night redoes it | report.py | 15-30 | 0.4.21, 0.11.9 #448 | skill | the morning skill tells the owner |
| Ticket notes: changed existing tests, "issue still open: partial", no automated tests, stop reason, outside checks not gating | report.py | 33-47 | 0.4.10, 0.4.7, 0.4.24, 0.9.19 #320 | skill | agent words in the event log; morning reads them |
| Report title `# night-flow report <date>` | report.py | 57 | v0.1 | plumbing | |
| "Night PR <url>: don't merge yet, the review left N finding(s)..." first, before any merge line | report.py | 58-60, 87-108 | 0.12.9 #512 | P2 | the review agent says done or question; a question means don't merge; one line, its words |
| Night branch on/not on the default branch yet | report.py | 61-62 | 0.4.30 #120 | P1 fact | `gh pr view` on the night PR; morning skill reads it |
| Night PR URL with CI: green / stopped: why / not waited for | report.py | 63-65, 111-118 | 0.11.7 #440 | P3 | GitHub shows the PR's checks |
| "Night PR not opened: why" (gh pr create failed) | report.py | 66-67 | 0.11.7 | P4 | a failed call's words |
| Merged / Stopped / Running sections, one line per ticket, runs and costs, time, temp folder, setup | report.py | 121-144 | v0.1, 0.4.10, 0.4.0 #62 | plumbing | the core of the short report |
| Temp folder kept named in the ticket line | report.py | 140-141 | 0.4.10 | drop | |
| Not started (N): queue tickets never started, with notReady reason | report.py | 152-168 | 0.4.3 #14 | plumbing | one line from queue minus started |
| "Night stopped: <reason>" per night stop | report.py | 70-71 | 0.4.x | P2 | |
| Follow-ups (N) section with "/night-flow:morning offers to file each" | report.py | 171-183 | 0.4.32 #118 | skill | |
| Opened during the night (issues created mid-night) | report.py | 190-194 | 0.4.25 | drop | GitHub lists issues by date |
| A person's commits on the night branch (later tickets rebased onto them) | report.py | 195-200 | 0.4.25 | P1 fact | `git log` on the branch shows authors |
| Labels removed from tickets / deleted from the repo | report.py | 201-209 | 0.4.22 | drop | goes with the per-ticket labels |
| "Total cost: $X (total_cost_usd; notional on a subscription)" | report.py | 74-76 | v0.1 | plumbing | one line |
| "Diff: git diff night-start-<date>..night/<date>" | report.py | 77 | 0.4.x (night review) | plumbing | one line |
| ## Review: review.md verbatim | report.py | 79-80 | 0.4.x | P2 | the review agent's words |
| Table cell helper: one line, no pipe, at most N characters | report.py | 213-215 | 0.4.11 #108 | skill | with fix_body |
| Night review "covered" items without `file:line` become open findings, plus a Covered section | report.py | 218-234 | 0.7.21 #260 | skill | review skill demands proof |
| A finding is fixed / not verified (no change to a file it names) / left | report.py | 237-241, 302-315 | 0.4.11, 0.4.23 #136 | skill | judgement; the fix agent's PR body says it |
| Review-fix PR body: summary, findings table, evidence, left for the morning, merge danger | report.py | 244-283 | 0.4.11 #108 | skill | the fix agent writes its own body (pr.md) |
| Fix head: merged / left every finding to you / stopped: why (PR) | report.py | 286-294 | 0.4.11, 0.12.9 #512 | P2 | its status and words |
| fix.json without `verified` (before #136): every un-left finding counts as fixed | report.py | 307, 311 | 0.4.23 #136 | drop | back-compat |
| Only the review's own findings count as left; a number outside is ignored | report.py | 93 | 0.12.9 #512 follow-ups | drop | with the left map |

#### report/report_gaps.py (176 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| ## Gaps: what went wrong in night-flow itself, from the night's files; heading fixed for the morning retro | report_gaps.py | 1-176 | 0.4.3 #14 | skill | the morning retro skill reads events.jsonl and runs/ and writes gaps itself (it already reads these files) |
| At most 10 evidence lines per gap, the rest counted | report_gaps.py | 12 | 0.4.3 #14 | skill | |
| A review.md that didn't finish ("Review <word>: ") is a gap, unless Ctrl+C/hang-up | report_gaps.py | 15-16, 71-76 | 0.4.3 #14 review, 0.12.6 #504 | skill | |
| Outlier: a ticket costing > 2x the median and >= $1 above it (3+ tickets) | report_gaps.py | 19-27, 139-149 | 0.4.3 #14 | skill | judgement |
| Outlier: a ticket taking > 2x median and >= 15 min above it | report_gaps.py | 151-154 | 0.4.3 #14 | skill | |
| Each night stop is a gap under its kind, with its night.log time | report_gaps.py | 55-58 | 0.4.18 | skill | |
| Each ticket stop not a night stop and not a terminal stop is a gap with log time, last run file, PR | report_gaps.py | 60-67 | 0.4.18 | skill | |
| A ticket still "running" with a dead night pid is "unfinished", with night.log's last line | report_gaps.py | 59, 68-70 | 0.4.x | P1 fact | dead pid is a fact; resume handles it; prose is the skill's |
| A stopped review fix is a gap, unless terminal | report_gaps.py | 78-82 | 0.4.x | skill | |
| Every kind-tagged log line is a gap, matched to its ticket by PR number | report_gaps.py | 85-98 | 0.4.18 | skill | |
| The review's stop that review.md already says is shown once | report_gaps.py | 107-111 | 0.9.x | drop | dedup between two outputs |
| Agent runs with permission_denials list the refused tools | report_gaps.py | 99-104 | 0.4.1 #6 | skill | raw in runs/ |
| A queue ticket that never started is a gap with its reason, unless blocked only by tonight's tickets, or the night ended early | report_gaps.py | 114-128 | 0.4.3 #14 | skill | |
| Queue at 500 tickets: "more may carry the label" | report_gaps.py | 129-136 | 0.4.3 #14 | plumbing | one warning line at queue read |
| Gaps section text: check + proposed ticket per kind (kinds.GAPS table) | report_gaps.py | 157-176 | 0.4.3 #14 | skill | the retro skill proposes |

#### report/end_report.py (123 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| At the end, record whether the night branch is on the default branch, with its PR; failure only logged | end_report.py | 27-39 | 0.4.30 #120 | P1 fact | GitHub's PR state; the morning skill asks GitHub |
| Night PR description rewritten from the night's files at the end; `gh pr edit` failure ignored | end_report.py | 41-46 | 0.11.7 #440 | plumbing | write report.md, then put it as the PR body |
| Write report.md and report.html; print page and markdown paths | end_report.py | 48-55 | 0.4.33 #110 | plumbing | report.md only |
| Close the live view first, so the summary goes below the old output | end_report.py | 56 | 0.7.25 #245 | drop | no live view |
| Never print the full report, piped too | end_report.py | 57 | 0.4.33 #110 | plumbing | print the path |
| On a terminal, the night in a box: counts, time, cost, merged PRs, stops, held line, branch line, 5 follow-ups | end_report.py | 58-70, 75-123 | 0.4.6 #83, 0.4.32 #118, 0.12.9 #512 | drop | report.md is short enough to read |
| "Next: /night-flow:morning" | end_report.py | 71 | 0.4.11 | plumbing | one line |
| Exit 1 after any stop, this start or an earlier one | end_report.py | 72 | 0.4.20 | plumbing | |

#### report/night_pr_body.py (137 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Night PR body: Summary, Before → after, Decisions made without you, Risks, Your checklist, Follow-ups | night_pr_body.py | 26-42 | 0.11.7 #440 | skill | one body = report.md; richer prose by the night review agent (it already reads every ticket) |
| Body made quiet(): @mentions in backticks, closing keywords broken ("Fixes issue #9") | night_pr_body.py | 42 | 0.11.10 #484 L7 | plumbing | a real GitHub side effect; keep quiet() (~20 lines, in github/issues.py) for any agent text posted |
| Body capped at 60,000 characters at a line, with a pointer to report.md | night_pr_body.py | 22-23, 45-49 | 0.11.7 | plumbing | GitHub's 65,536 limit; one cut helper shared with MAX_BODY |
| Summary: don't merge yet first, counts, cost, time from the log, CI on this PR, stops, not started, night stops | night_pr_body.py | 52-72 | 0.11.7 #440, 0.12.9 #512 | plumbing | same lines as report.md |
| Before → after: the code agent's summary's first line per merged ticket | night_pr_body.py | 75-78 | 0.11.7 #440 | P2 | the agent's done words |
| Decisions the code agent made that the ticket didn't settle | night_pr_body.py | 81-83 | 0.11.7 #440 | P2 | agent words |
| Risks: red flags accepted by ticket reviews; night review findings and their fate; by-hand count | night_pr_body.py | 86-126 | 0.11.7 #440, 0.11.3 #420 | skill | the review agent writes risks |
| Checklist: each by-hand criterion with its command, unless the command is already in the text | night_pr_body.py | 129-137 | 0.11.7, 0.11.10 | skill | |

#### report/report_html.py (361 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Self-contained report.html: inline CSS, light/dark, no JS, no outside assets | report_html.py | 1-43, 309-350 | 0.4.33 #110 | drop | the morning skill can make a page or artifact from events.jsonl if wanted |
| Mini Markdown→HTML (headings shifted, lists, tables, code blocks, inline code/bold/links/bare URLs) | report_html.py | 46-150 | 0.4.33 #110 | drop | |
| Repo URL from the night's record, else from a PR link (old nights) | report_html.py | 153-161 | 0.4.33 | drop | back-compat |
| Header: held line, counts, time, cost, bar | report_html.py | 164-184 | 0.4.33, 0.12.9 | drop | |
| Ticket card: status, links, labels, time, step table, notes, full stop reason, ticket review and after-fix, images | report_html.py | 193-240 | 0.4.33 #110 | drop | |
| Not-run tickets as cards with their reason | report_html.py | 320-327 | 0.4.33 | drop | |
| Timeline bars per ticket, colours by step kind, waits grey | report_html.py | 243-267 | 0.4.33 #110 | drop | |
| Night review and review-fix table | report_html.py | 270-294 | 0.4.33 | drop | |
| Morning notes first, morning risk last | report_html.py | 297-300, 314, 338 | 0.4.33, 0.4.14 | skill | morning writes its own output |
| Raw files linked, runs/ listed | report_html.py | 339-343 | 0.4.33 | drop | |
| A cleaned night keeps its page (no rewrite) | report_html.py | 353-361 | 0.4.33 | drop | back-compat |

#### report/board.py (140 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Live board redrawn every 0.25 s; every 240 s plain lines to night.log (and terminal when not live) | board.py | 29-43 | 0.3.0 #17, 0.4.6 #83 | drop | print one line per event; `tail -f events.jsonl` for detail |
| Board built from results, queue, running agents, stops, snapshot, settings, warnings | board.py | 45-75 | 0.9.20 | drop | |
| Board uses at most two thirds of the terminal height | board.py | 77-87 | 0.7.25 #245 | drop | |
| Ticket state: merged/stopped, running, waiting, unfinished (left by an earlier start), queued | board.py | 90-102 | 0.4.11, 0.9.20 | drop | |
| Running agent's current command shown | board.py | 54-56 | 0.11.4 #425 | drop | |
| Queued ticket: "won't run tonight: #12 stopped" when its blocker stopped; blocker still running: plain reason | board.py | 129-140 | 0.4.11 #103 | drop | the end report's not-started line says it |

#### report/view.py (525 lines)

| Rule | File | ~Lines | Origin | Fate | Why |
|---|---|---|---|---|---|
| Live view only on a TTY with TERM not dumb; else plain lines | view.py | 22-24 | 0.4.0 #63 | drop | always plain lines |
| Per-thread owner key: what a ticket's thread does goes to that ticket | view.py | 72-89 | 0.4.0 #63 | drop | events carry the ticket number |
| doing(): same text keeps its time; old text goes to history | view.py | 91-99 | 0.8.5 #304 | drop | |
| waiting(): a rate-limit wait inside a Doing, then the Doing comes back | view.py | 105-120 | 0.4.0 #63 | drop | |
| Queue waits keep their time while unchanged | view.py | 122-129 | 0.4.11 | drop | |
| Notes and warnings per ticket / for the night | view.py | 131-141 | 0.4.11 #103 | drop | warnings become events |
| Costs per key | view.py | 143-146 | 0.4.x | drop | in run events |
| Lines printed before the board stay at its top; later ones scroll above it | view.py | 168-181, 206-216 | 0.7.25 #245 | drop | |
| Alternate screen (`ESC[?1049h`), given back on close | view.py | 183-204 | 0.7.25 #245 | drop | |
| Colours unless NO_COLOR; OSC 8 links on known terminals; NIGHT_FLOW_LINKS=0/1 overrides | view.py | 219-230, 299-329 | 0.4.6 #83 | drop | |
| Spinner frames | view.py | 222 | 0.4.6 #83 | drop | |
| A running ticket shows its latest 4 finished steps (skipping "checking the ...") | view.py | 233, 433-449 | 0.9.20 | drop | |
| Labels shown as sonnet / tests-off / solo | view.py | 236 | 0.4.0 #62 | drop | |
| Short names for Doing texts (rebase, waiting for CI, merging, worktree, setup, push) | view.py | 239-248 | 0.8.5 #304 | drop | |
| Board shows 2 latest notes per ticket | view.py | 268, 424-430 | 0.4.11 #103 | drop | |
| A stop reason on the board: at most 3 lines, "… (full reason in report.md)" | view.py | 271-296 | 0.4.11, 0.9.5 | drop | |
| Fit a line to the width with colours and links closed | view.py | 336-352 | 0.4.6 | drop | |
| Board timer "12s", "3m 05s", "1h 02m" | view.py | 355-362 | 0.4.6 | drop | |
| Progress bar: merged █, stopped ▓, running ▒, rest ░ | view.py | 372-382 | 0.4.6 | drop | |
| Board head: repo, night, cap, model, settings line, counts, time, cost, night/queue activity, warnings, night stops | view.py | 385-414 | 0.4.6, 0.4.9 | drop | |
| A done ticket's PR printed as a full URL before the title (any terminal opens it) | view.py | 478-481 | 0.4.9 | drop | |
| Stopped ticket's next step: "next: /night-flow:morning" or "the next night redoes it" | view.py | 492-497 | 0.4.21 | drop | |
| Grouping: running, then waiting/queued/unfinished, then done in number order | view.py | 500-518 | 0.4.6 | drop | |
| Over the height: drop history first, then count the hidden rows | view.py | 520-525 | 0.7.25 | drop | |

**Row count: 321.**

