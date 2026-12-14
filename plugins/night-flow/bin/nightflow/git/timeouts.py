"""Which change to a protected line only adds or raises a test's own timeout (#506): a rule on
the line's text, no judgement."""

import re

NUM = r"(\d[\d_]*)"
TEST_NAMES = r"(?:it|test|describe|suite|beforeAll|beforeEach|afterAll|afterEach)"
# the start of a test, suite or hook call: `it(`, `describe.each([1, 2])(`; not `test = f(`
TEST_OPENER = re.compile(r"\s*" + TEST_NAMES + r"(?:\.\w+)*(?:\([^()]*\))*\(")
OPTION = r"\{\s*timeout\s*:\s*" + NUM + r"\s*\}"  # `{ timeout: 10000 }`
# the end of a test's function, then its timeout, closing the call: `}, 10000)`,
# `}, { timeout: 10000 });`
TIMEOUT_AT_END = re.compile(r"(\s*)\}\s*,\s*(?:" + OPTION + "|" + NUM + r")\s*\)(\s*;?\s*)")
# the options right after a test's quoted name: `it("x", { timeout: 10000 }, ...`
QUOTED_NAME = r"""(?:'[^']*'|"[^"]*"|`[^`]*`)"""
TIMEOUT_OPTIONS = re.compile(
    r"(\s*(?:it|test|describe|suite)(?:\.\w+)*\(\s*"
    + QUOTED_NAME
    + r"\s*,\s*)"
    + OPTION
    + r"\s*,(.*)"
)
# pytest's marker, on a line of its own: `@pytest.mark.timeout(60)`
PYTEST_TIMEOUT = re.compile(r"(\s*)@pytest\.mark\.timeout\(\s*" + NUM + r"\s*\)\s*")
# what a pytest marker may sit right above: another decorator, a test function or test class
MARKS_A_TEST = re.compile(r"\s*(?:@|(?:async\s+)?def\s+test|class\s+Test)")


def timeout_number(text):
    """A timeout's number: `60_000` is 60000."""
    return int(text.replace("_", ""))


def without_timeout(line, python):
    """`line` without its timeout, and that timeout (None when it has none). In a Python file
    (`python`) only pytest's marker counts, elsewhere only vitest's and jest's forms."""
    m = PYTEST_TIMEOUT.fullmatch(line) if python else None
    if m:
        return m.group(1) + "@pytest.mark.timeout()", timeout_number(m.group(2))
    m = None if python else TIMEOUT_AT_END.fullmatch(line)
    if m:
        return m.group(1) + "})" + m.group(4), timeout_number(m.group(2) or m.group(3))
    m = None if python else TIMEOUT_OPTIONS.fullmatch(line)
    if m:
        return m.group(1) + m.group(3).lstrip(), timeout_number(m.group(2))
    return line, None


def closes_test(lines, j):
    """`lines[j]` closes a test, suite or hook call: the nearest line before it with the same
    indent opens one and leaves only that call's `(` open."""
    indent = lines[j][: len(lines[j]) - len(lines[j].lstrip())]
    above = (x for x in reversed(lines[:j]) if x.strip() and x.startswith(indent))
    opener = next((x for x in above if not x[len(indent)].isspace()), "")
    m = TEST_OPENER.match(opener)
    return bool(m) and only_this_call_open(opener[m.end() :])


def only_this_call_open(rest):
    """`rest`, the text after a call's `(`, leaves that call open and nothing else: counting
    parens outside quotes, the depth never drops to 0 and ends at 1."""
    depth, quote = 1, None
    for c in rest:
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"`":
            quote = c
        elif c in "()":
            depth += 1 if c == "(" else -1
            if depth == 0:
                return False
    return depth == 1


def timeout_raised(old, lines, j, python):
    """`lines[j]` is the protected line `old`, unchanged or with a test's timeout added or
    raised: the same once both lose their timeout, its timeout above 0 (no limit) and at least
    `old`'s, `old`'s not 0, and a closing `}, N)` closes a test, suite or hook call."""
    new = lines[j]
    if new == old:
        return True
    (was, before), (now, after) = without_timeout(old, python), without_timeout(new, python)
    if was != now or not after or before == 0 or after < (before or 0):
        return False
    return python or not TIMEOUT_AT_END.fullmatch(new) or closes_test(lines, j)


def inserted_timeout(lines, i, python):
    """The timeout of `lines[i]` when it only carries one for the test below it: in a Python
    file, pytest's marker with a number above 0, right above a decorator, a test function or a
    test class. Else -1."""
    m = PYTEST_TIMEOUT.fullmatch(lines[i]) if python else None
    below = lines[i + 1] if i + 1 < len(lines) else ""
    if m and timeout_number(m.group(2)) > 0 and MARKS_A_TEST.match(below):
        return timeout_number(m.group(2))
    return -1


def highest_timeout(block, python):
    """The highest timeout the lines of `block` set, 0 with none."""
    return max((without_timeout(line, python)[1] or 0 for line in block), default=0)
