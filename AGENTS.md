# agent-flows

Reusable Claude Code workflows, each a plugin. The main one is night-flow (`plugins/night-flow/`).

## Public repo

Everything here is public: code, commits, issues, PRs and comments. Write generic content only: no real names, emails or home-folder paths, and nothing from private projects.

## Installed plugins

Skills night-flow builds on (for example Matt Pocock's) are installed at
`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`. Read them there.

## Tests and lint

`.github/workflows/ci.yml` is the source of truth. Install the `coverage` and `ruff` versions it pins, then from the repo root:

```bash
coverage run -m unittest discover -s plugins/night-flow/bin && coverage report --fail-under=25
python3 -m unittest discover -s .github/scripts
ruff check && ruff format --check
python3 .github/scripts/check_limit.py plugins
```

## Bench

The bench (night-flow against another workflow on the same tickets) lives on the `bench` branch, not on `main`. Start with `git show origin/bench:bench/README.md`.
