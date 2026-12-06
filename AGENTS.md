# agent-flows

## Public repo

This repo is public. In code, commits, issues, PRs and comments, write generic content only: no real names, emails or home-folder paths, and nothing from private projects.

## night-flow principles

When you design or review a night-flow change, read [plugins/night-flow/PRINCIPLES.md](plugins/night-flow/PRINCIPLES.md): a review uses it as night-flow's standards.

## Installed plugins

When a night-flow skill builds on another plugin's skill (for example Matt Pocock's), read that skill at `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`.

## Tests and lint

Code targets Python 3.9 with no packages. `.github/workflows/ci.yml` is the source of truth: it also gates coverage and checks that JSON files parse. Install the `coverage` and `ruff` versions it pins, then from the repo root:

```bash
coverage run -m unittest discover -s plugins/night-flow/bin && coverage report
python3 -m unittest discover -s .github/scripts
ruff check && ruff format --check
python3 .github/scripts/check_limit.py plugins
```

## Releasing night-flow

Every PR that changes shipped `plugins/night-flow/` files bumps a patch version (CI checks it); those PRs don't need a real night. Before a 0.x.0 release PR, run the smoke night and paste its report into that PR: fake-`gh` tests miss what only a real night shows. From the root of the release PR's checkout:

```bash
bench/smoke.py <owner>/nf-smoke-<version> --yes
```

It creates a plain public repo, as a user's would be: the bench seed and three tickets, with GitHub's default settings and no `.night-flow.json`, ruleset or auto-merge. It labels the tickets for tonight and writes cheap settings (Sonnet, `cap` 2, one fix try) to the repo's file under `~/.night-flow`, as prep would, then prints the commands that start the night and print its report, both with this checkout's `night-flow`, and last the cleanup for after the report is in the PR: it archives the night state, then deletes the repo, its clone and its state (`--keep` leaves it out). Without `--yes` it only prints what it would create. The night takes a merge, a rebase conflict, a gate fix, each ticket's review, a blocked ticket, a stop on a question, and the night's review with its fix; the docstring of `bench/smoke.py` says how, and which paths can be skipped. Say in the PR which paths the report shows. Expected: a few dollars and under 15 minutes, until a first real run gives numbers (each agent run is capped at $2).

A 0.x.0 release PR without the report isn't ready to merge. The smoke night needs a signed-in `claude` and `gh`; if you can't run it, say so in the PR.

## Bench

For anything about the bench (night-flow against another workflow on the same tickets), work on the `bench` branch. `main` has an older copy of `bench/`, plus `bench/smoke.py`. Start with `git show origin/bench:bench/README.md`.
