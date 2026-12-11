# night-flow coding standards

How night-flow's code is shaped, so a person can read it like a story. The words come from [GLOSSARY.md](GLOSSARY.md). A code review of a night-flow PR checks the change against each judgement rule below; ruff checks the rest.

## Judgement rules (the code review checks these)

1. **One module, one job.** A module does one thing you can name in a few words, and its docstring says what. A module whose docstring needs "and" to say its job is two modules.
2. **One step, one job.** A step has one job and one answer. Every decision about what happens next (stop, fix, re-run, merge) belongs to the flow, not to a step.
3. **A step whose brief asks for two results is split** into two steps, each with its own answer and verify.
4. **No mixins.** An object holds its parts as plain objects it was given or built, so a reader can see where each field comes from.
5. **Each module's fields are set in its constructor.** No field appears later, and no code asks `hasattr` or `getattr` whether a field exists yet.

## Failure review (every change answers these)

A night runs unattended for hours against a real GitHub, a real git and real agents. Every PR body answers these three questions for its change, and the review checks the answers:

1. **What if GitHub, git or an agent fails halfway?** A call can fail temporarily, fail only for writes, land and still return an error, hang, or be refused by a rule. An agent can stop, run past its limit, or leave a half-done rebase. Say what the change does in each case that applies, and name the test that shows it (the fake world in `tests/night-flow/fake_world.py` can switch each of these on).
2. **What if two tickets run at the same time?** Name any state the change shares between ticket threads (files, counters, clocks, git refs, the queue) and what keeps it safe.
3. **What does the owner see?** The night.log line, the report and the night PR, for success and for each failure above. A stop says why in a few words, never a whole command line or PR body.

## Layout (a test checks this)

`bin/nightflow/` is in layers. Each layer imports only the basics and the layers below it, never one beside it or above it; `tests/night-flow/test_layers.py` names any import that does.

1. **Basics**, at the top of the package: `core`, `text`, `kinds`, `stops`, `process`, `settings`.
2. **`folder/`** (the night folder and its files), **`git/`** (the repo through git: worktrees, test files, protected lines), **`github/`** (every `gh` call, issue text, the repo's CI facts, preflight).
3. **`agent/`**: one agent run, from its command to its answer, and the step cards in `agent/steps/`.
4. **`report/`**: what the owner sees: the board and view, the report, its page and gaps.
5. **`flows/`**: a ticket's way to merged, and the night review's.
6. **`night/`**: the night itself: its open, queue, stops and cleanup, and the nights on disk.
7. **`cli`**, at the top of the package, runs it all.

A new module goes in the lowest layer whose modules it needs. `nightflow/__init__.py` gathers every module and its names as `nf.<name>` for the tests.

## Mechanical rules (ruff checks these)

`ruff.toml` holds these rules and their caps:

- Every module starts with a docstring that says its job (D100).
- A function stays small: at most 40 statements (PLR0915), 12 branches (PLR0912), a complexity of 10 (C901) and 6 arguments (PLR0913).

No function is over a cap: no `# noqa` for these rules. A function that grows past one is split into smaller ones, never excused or given a higher cap.
