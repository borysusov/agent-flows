"""The fact list a ticket review reads: from git alone, which test files and check configs a
branch changed, and the commits (with their reasons) that changed them. It lists files by
their paths; the review judges each change (ADR 0003)."""

import re

# a test file in a common layout, by its path: a tests/ or spec/ folder, or a test_ name or a
# .test. / .spec. part
TEST = re.compile(r"(^|/)(tests?|specs?|__tests__)/|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$")
# a lint, type-check or test config, by its file name
CHECK_CONFIG = re.compile(
    r"(^|/)(\.eslintrc[^/]*|eslint\.config\.\w+|tsconfig[^/]*\.json|\.prettierrc[^/]*|biome\.json"
    r"|(jest|vitest|playwright|cypress)\.config\.\w+|\.mocharc[^/]*|pyproject\.toml|setup\.cfg"
    r"|tox\.ini|pytest\.ini|ruff\.toml|\.ruff\.toml|mypy\.ini|\.flake8|\.golangci\.ya?ml)$",
    re.I,
)
FACT_LIST = "fact-list.md"


def commits(repo, wt, since, path):
    """Each commit after `since` that changed `path`: its short hash and message, one line."""
    out = repo.git("log", "-z", "--format=%h %B", f"{since}..HEAD", "--", path, cwd=wt)
    return [" ".join(c.split()) for c in out.split("\0") if c.strip()]


def listed(repo, wt, files, since, changed):
    """`files` as list lines, each with the commits after `since` that changed it, `changed`
    the words before them."""
    lines = []
    for path in files:
        made = commits(repo, wt, since, path)
        if not made:
            lines.append(f"- `{path}`: unchanged since")
            continue
        lines.append(f"- `{path}`, {changed}:")
        lines += [f"  - {c}" for c in made]
    return "\n".join(lines or ["- none"])


def fact_list(repo, wt, n, base, written):
    """Ticket `n`'s fact list: the files its test agent committed (`written`, a range, or "")
    and what changed them since, then the test files from before the ticket and the check
    configs the branch changed since it left the night branch `base`."""
    mine = repo.changed(wt, written) if written else []
    branch = f"origin/{base}...HEAD"
    before = [f for f in repo.changed(wt, branch, "MD") if TEST.search(f) and f not in mine]
    configs = [f for f in repo.changed(wt, branch) if CHECK_CONFIG.search(f)]
    since = f"origin/{base}"
    return (
        f"# Fact list for #{n}\n\n"
        "What git shows about this branch's test files and check configs. Judge each change "
        "listed under a file, as your skill says.\n\n"
        "## The test agent's files\n\n"
        f"{listed(repo, wt, mine, written.split('..')[-1], 'changed since by')}\n\n"
        "## Test files from before this ticket that this branch changed\n\n"
        f"{listed(repo, wt, before, since, 'changed by')}\n\n"
        "## Check configs this branch changed\n\n"
        f"{listed(repo, wt, configs, since, 'changed by')}\n"
    )
