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

1. **What if GitHub, git or an agent fails halfway?** A call can fail temporarily, fail only for writes, land and still return an error, hang, or be refused by a rule. An agent can stop, run past its limit, or leave a half-done rebase. Say what the change does in each case that applies, and name the test that shows it (the fake world in `tests/night-flow/fake_world.py` can switch each of these on). Stopping the ticket with the failing call's own words is the usual answer: more code needs a real night that hit it, or work it would lose (principle 1).
2. **What if something else runs at the same time?** Tickets run one at a time, but the live screen has a thread of its own, the owner works in the same checkout, and a second command or another repo's night may start. Name any state the change shares with them (files, git refs, the terminal) and what keeps it safe.
3. **What does the owner see?** The event's line, the report and the night PR, for success and for each failure above. A stop says why in a few words, never a whole command line or PR body.

## Layout (a test checks this)

The script is one flat package, `bin/nf/`, one module per job, and `bin/night-flow` starts it. A module imports only the ones on the lines above its own; `tests/night-flow/test_layers.py` names any import that doesn't.

1. **No imports of ours**: `events` (the log), `facts` (the fact list), `github` (every GitHub read and write), `leftovers`, `own_git`, `quiet`, `steps` (the steps table).
2. `outside` (the one gateway to gh, git and claude) and `report`.
3. `ci_wait` (a PR's checks, then its merge), `config`, `frame` (what the live screen shows), `lock` and `repo` (git).
4. `agent` (one agent run) and `screen`.
5. `change`: a branch from its review to merged, and `worktree`: where agents work, from ready to closed.
6. `ticket`: a ticket's steps before that.
7. `end`: the night's review, its fix and the night PR.
8. `night`: the whole night.
9. `cli`: the commands.

A new module goes on the highest line below the ones it needs.

## Mechanical rules (ruff checks these)

`ruff.toml` holds these rules and their caps:

- Every module starts with a docstring that says its job (D100).
- A function stays small: at most 40 statements (PLR0915), 12 branches (PLR0912), a complexity of 10 (C901) and 6 arguments (PLR0913).

No function is over a cap: no `# noqa` for these rules. A function that grows past one is split into smaller ones, never excused or given a higher cap.
