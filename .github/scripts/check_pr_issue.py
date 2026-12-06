#!/usr/bin/env python3
"""Fail if a pull request's body names no issue: nothing is added without a ticket.

Accepted, in any case: `Closes #N`, `Fixes #N`, `Resolves #N` (and GitHub's other forms of
those words, e.g. `Fixed`), or `Part of #N`. A bare `#N` doesn't count.

Run: PR_BODY="..." python3 .github/scripts/check_pr_issue.py
"""

import os
import re
import sys

REF = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part\s+of)\s*:?\s+#\d+\b",
    re.IGNORECASE,
)
MESSAGE = (
    "The PR body names no issue: add a line like `Closes #N` "
    "(or `Fixes #N`, `Resolves #N`, `Part of #N`)."
)


def names_issue(body):
    """True if the body links an issue in one of the accepted forms."""
    return REF.search(body or "") is not None


if __name__ == "__main__":
    if names_issue(os.environ.get("PR_BODY", "")):
        sys.exit(0)
    print(MESSAGE)
    sys.exit(1)
