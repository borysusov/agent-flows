"""Which files hold tests: the one test-path rule, and the test files commits changed."""

import re

from .. import process

# a file that holds tests or the support they share (a conftest, a test tool's config, a
# fixture, mock, golden-file or snapshot folder), by its path: the one rule is_test() reads
# (#101, #321, #386, #475)
TEST_PATH = re.compile(
    r"(^|/)(tests?|specs?|__tests__|e2e|cypress|fixtures|__fixtures__|__mocks__"
    r"|testdata|__snapshots__)/"
    r"|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$|(^|/)(conftest|tests)\.py$"
    r"|[._-](test|spec)\.\w+\.snap$|(^|/)snapshots/[^/]*\.snap$"
    r"|(^|/)(playwright|vitest|jest|cypress)\.config\.\w+$"
    # .NET, Xcode and JVM, only where the name is their convention (#475), with a capital T or
    # S, so "contests", "Latest" or an ABTest.tsx are no tests: a MyApp.Tests/ or AppTests/
    # folder, a CalcTests.cs, FooTests.swift, CalcTest.java, TestCalc.cs or CalcSpec.kt file
    r"|(^|/)(?-i:[^/]+\.Tests?|[^/]*Tests)/"
    r"|(?-i:Tests\.(cs|fs|swift|m|java|kt|scala)|Test\.(cs|fs|java|kt|scala|m))$"
    r"|(^|/)(?-i:Test[A-Z]\w*\.(java|cs)|\w+Spec\.(kt|scala))$",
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
    out = process.run(
        "git", "diff", "--name-status", "-z", "--no-renames", f"{since}..{until}", cwd=wt
    )
    fields = out.split("\0")  # status, path, status, path, ...: each path as it is (#484 L4)
    return [
        name
        for status, name in zip(fields[::2], fields[1::2])
        if status in ("M", "D") and (name in tests or is_test(name))
    ]
