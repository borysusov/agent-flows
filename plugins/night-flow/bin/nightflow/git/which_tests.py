"""Which files hold tests: the one test-path rule, and the test files commits changed."""

import re

from .. import process

# a file that holds tests or the support they share (a conftest, a test tool's config, a
# fixture, mock, golden-file or snapshot folder), by its path: the one rule is_test() reads
# (#101, #321, #386)
TEST_PATH = re.compile(
    r"(^|/)(tests?|specs?|__tests__|e2e|cypress|fixtures|__fixtures__|__mocks__"
    r"|testdata|__snapshots__)/"
    r"|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$|(^|/)(conftest|tests)\.py$"
    r"|[._-](test|spec)\.\w+\.snap$|(^|/)snapshots/[^/]*\.snap$"
    r"|(^|/)(playwright|vitest|jest|cypress)\.config\.\w+$",
    re.I,
)


# the repo's CI, which no fix step may change, like a test it found
WORKFLOWS = ".github/workflows/"


def is_test(path):
    """A file that holds tests or their support, by its path: the one test-path rule, for the
    report, the test writer's verify (its fixed test too) and the fix steps' (#101, #321)."""
    return bool(TEST_PATH.search(path))


def edited_tests(wt, since, until="HEAD", tests=()):
    """The files that held tests at `since` and that the commits `since..until` changed or
    deleted: by their path, or named in `tests`. A new test file is not in it: adding a test
    changes none."""
    rows = process.run("git", "diff", "--name-status", "--no-renames", f"{since}..{until}", cwd=wt)
    return [
        name
        for status, _, name in (r.partition("\t") for r in rows.splitlines())
        if status in ("M", "D") and (name in tests or is_test(name))
    ]
