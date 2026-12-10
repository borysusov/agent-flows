"""The red flags in a ticket's diff: where its change may have lowered the bar to pass (#420)."""

import re

from .which_tests import WORKFLOWS, is_test

# a lint, type-check, test or CI config, by its path
CHECK_CONFIG = re.compile(
    r"(^|/)(\.eslintrc[^/]*|eslint\.config\.\w+|tsconfig[^/]*\.json|ruff\.toml|\.ruff\.toml"
    r"|mypy\.ini|\.mypy\.ini|setup\.cfg|tox\.ini|\.flake8|\.pylintrc|pylintrc|pytest\.ini"
    r"|pyproject\.toml|(jest|vitest|playwright|cypress|karma)\.config\.\w+|\.mocharc[^/]*"
    r"|biome\.jsonc?|\.prettierrc[^/]*|\.stylelintrc[^/]*|\.pre-commit-config\.yaml"
    r"|\.gitlab-ci\.yml|\.circleci/[^/]+)$",
    re.I,
)
# a comment or call that turns a check off: for a line, a file, or a test
DISABLE = re.compile(
    r"@ts-ignore|@ts-expect-error|@ts-nocheck|eslint-disable|#\s*noqa|#\s*type:\s*ignore"
    r"|\b(it|test|describe|context)\.(skip|only)\(|\bx(it|describe)\(|mark\.skip|unittest\.skip"
    r"|pytest\.skip\("
)


def is_check_config(path):
    return bool(CHECK_CONFIG.search(path)) or path.startswith(WORKFLOWS)


def files_of(diff):
    """The `diff` (git diff's text) per file: [(path, new, deleted, added lines, removed
    lines)], each line without its +/-."""
    files = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            files.append([line.rsplit(" b/", 1)[-1], False, False, [], []])
        elif not files or line.startswith(("+++ ", "--- ")):
            continue
        elif line.startswith("new file mode"):
            files[-1][1] = True
        elif line.startswith("deleted file mode"):
            files[-1][2] = True
        elif line.startswith("+"):
            files[-1][3].append(line[1:])
        elif line.startswith("-"):
            files[-1][4].append(line[1:])
    return files


def red_flags(diff, at_start=None):
    """The red flags in a ticket's `diff`, one line each: a changed check config, a new
    disable comment (not one the diff only moves), a deleted test file, or removed or changed
    lines of one. A new file is no test it weakens. `at_start(path)`: the file's lines at the
    night's start ([] if it had none), so a test an earlier ticket added or extended tonight is
    named as that, not as an existing test (#437); None counts every test as existing."""
    flags = []
    for path, new, deleted, added, removed in files_of(diff):
        if is_check_config(path):
            flags.append(f"`{path}`: changes a lint, type-check, test or CI config")
        moved = {line.strip() for line in removed}
        flags += [
            f"`{path}`: adds `{line.strip()}`"
            for line in added
            if DISABLE.search(line) and line.strip() not in moved
        ]
        if is_test(path) and not new and (deleted or removed):
            flags.append(test_flag(path, deleted, removed, at_start))
    return flags


def test_flag(path, deleted, removed, at_start):
    """The red flag of a test file `path` the diff deletes or whose `removed` lines it removes
    or changes: an existing test's when a removed line was in it at the night's start."""
    existing = at_start is None or bool(set(removed) & set(at_start(path)))
    if deleted:
        return f"`{path}`: deletes " + (
            "an existing test file" if existing else "a test an earlier ticket added tonight"
        )
    many = "line" if len(removed) == 1 else "lines"
    whose = "an existing test" if existing else "a test an earlier ticket added tonight"
    return f"`{path}`: removes or changes {len(removed)} {many} of {whose}"


def red_flags_md(flags):
    """The handoff text for the ticket review: the `flags`, numbered, with what it must do with
    each; None when there are none."""
    if not flags:
        return None
    return (
        "# Red flags in this change\n\n"
        "The script found these places where the change may have lowered the bar to pass: a "
        "loosened check, a disable comment, a weakened test. Handle each one: make it a "
        "finding, or say in `redFlags` why it is right (the ticket asks for it, or nothing "
        "weaker passes). A red flag your answer leaves unexplained stops the ticket.\n\n"
        + "".join(f"{i}. {flag}\n" for i, flag in enumerate(flags, 1))
    )
