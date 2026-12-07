# night-flow coding standards

How night-flow's code is shaped, so a person can read it like a story. The words come from [GLOSSARY.md](GLOSSARY.md). A code review of a night-flow PR checks the change against each judgement rule below; ruff checks the rest.

## Judgement rules (the code review checks these)

1. **One module, one job.** A module does one thing you can name in a few words, and its docstring says what. A module whose docstring needs "and" to say its job is two modules.
2. **One step, one job.** A step has one job and one answer. Every decision about what happens next (stop, fix, re-run, merge) belongs to the flow, not to a step.
3. **A step whose brief asks for two results is split** into two steps, each with its own answer and verify.
4. **No mixins.** An object holds its parts as plain objects it was given or built, so a reader can see where each field comes from.
5. **Each module's fields are set in its constructor.** No field appears later, and no code asks `hasattr` or `getattr` whether a field exists yet.

## Mechanical rules (ruff checks these)

`ruff.toml` holds these rules and their caps:

- Every module starts with a docstring that says its job (D100).
- A function stays small: at most 40 statements (PLR0915), 12 branches (PLR0912), a complexity of 10 (C901) and 6 arguments (PLR0913).

A function over a cap today carries `# noqa: <rule>` on its `def` line. Those comments are the exception list, by function name; list them with `grep -rnE "noqa: .*(C901|PLR09)" plugins`. The list only shrinks: a new function stays under the caps.
