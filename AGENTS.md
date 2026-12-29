# agent-flows

## Public repo

This repo is public. In code, commits, issues, PRs and comments, write generic content only: no real names, emails or home-folder paths, and nothing from private projects.

## night-flow principles

When you design or review a night-flow change, read [plugins/night-flow/PRINCIPLES.md](plugins/night-flow/PRINCIPLES.md): a review uses it as night-flow's standards. Use the words in [GLOSSARY.md](plugins/night-flow/GLOSSARY.md), and shape code by [CODING-STANDARDS.md](plugins/night-flow/CODING-STANDARDS.md).

## Installed plugins

When a night-flow skill builds on another plugin's skill (for example Matt Pocock's), read that skill at `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`.

## Tests and lint

Code targets Python 3.9 with no packages. `.github/workflows/ci.yml` is the source of truth: it also gates coverage and checks that JSON files parse. Install the `coverage` and `ruff` versions it pins, then from the repo root:

```bash
coverage run -m unittest discover -s tests/night-flow && coverage report --fail-under=90
python3 -m unittest discover -s .github/scripts
python3 -m unittest discover -s bench
ruff check && ruff format --check
python3 .github/scripts/check_limit.py plugins tests
python3 .github/scripts/check_consistency.py
python3 .github/scripts/check_version_bump.py origin/main
find plugins -name '*.json' -print0 | xargs -0 -n1 python3 -m json.tool > /dev/null
```

night-flow's tests and their fakes live in `tests/night-flow/`, outside the shipped plugin: a change only there needs no version bump. One file: `python3 -m unittest discover -s tests/night-flow -p test_core.py`.

## Releasing night-flow

Every PR that changes shipped `plugins/night-flow/` files bumps a patch version (CI checks it); those PRs don't need a real night. Fake-`gh` tests miss what only a real repo shows, so before a 0.x.0 release PR, from the root of its checkout:

1. **Fresh-user review.** Run the prompt in [bench/fresh-user.md](bench/fresh-user.md) in a fresh session. It is read only and walks a new user's path on different repos.
2. **Smoke night** on a throwaway repo: `bench/smoke.py <owner>/nf-smoke-<version> --yes`, then the commands it prints, in order. Its docstring says what it creates, which hard paths the nights take and what causes each, the cost, and the cleanup. Its `check` command says which paths ran.
3. **Real prep** on a fresh plain throwaway repo with a few open tickets: run `/night-flow:prep` there. Check the labels it set, the settings it kept on the computer, and the start command it printed; check it wrote no file into the repo and opened no PR.

Paste the three reports and what `check` printed into the PR. A 0.x.0 release PR without all three isn't ready to merge. All three need a signed-in `claude` (the smoke night and prep also `gh`); if you can't run one, say so in the PR.

## Bench

For anything about the bench (night-flow against another workflow on the same tickets), work on the `bench` branch. `main` has an older copy of `bench/`, plus `bench/smoke.py`. Start with `git show origin/bench:bench/README.md`.
