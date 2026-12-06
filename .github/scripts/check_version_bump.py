#!/usr/bin/env python3
"""Fail if a change touches a plugin's shipped files but keeps its version.

`claude plugin update` keeps the installed copy while plugin.json's version is the same,
so a change without a bump never reaches anyone who already has the plugin.

Run: python3 .github/scripts/check_version_bump.py BASE   (e.g. origin/main; CI passes HEAD^1)
"""

import json
import subprocess
import sys
from pathlib import PurePosixPath

MANIFEST = ".claude-plugin/plugin.json"


def git(repo, *args):
    cmd = ["git", "-C", repo, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout  # noqa: S603


def plugin_of(path):
    """The plugin folder ("plugins/<name>") a shipped file belongs to, or None.

    Not shipped: files outside plugins/<name>/, tests (test_*.py) and the plugin's
    README.md, which changes nothing in the installed plugin.
    """
    p = PurePosixPath(path)
    if len(p.parts) < 3 or p.parts[0] != "plugins":
        return None
    if (p.name.startswith("test_") and p.suffix == ".py") or p.parts[2:] == ("README.md",):
        return None
    return "/".join(p.parts[:2])


def version(repo, rev, plugin):
    """The version in the plugin's manifest at rev, or None if it has none there."""
    try:
        return json.loads(git(repo, "show", f"{rev}:{plugin}/{MANIFEST}")).get("version")
    except subprocess.CalledProcessError:  # no manifest at rev: a new plugin
        return None


def problems(base, repo="."):
    """One message per plugin whose shipped files changed since base with the same version."""
    # From the merge base, so only this branch's changes count. In CI HEAD is the PR's
    # merge commit and base its first parent, so the merge base is the base itself.
    since = git(repo, "merge-base", base, "HEAD").strip()
    changed = git(repo, "diff", "--name-only", "--no-renames", "-z", since, "HEAD")
    plugins = sorted({p for p in map(plugin_of, changed.split("\0")) if p})
    found = []
    for plugin in plugins:
        old = version(repo, since, plugin)
        if old is not None and old == version(repo, "HEAD", plugin):
            found.append(
                f"{plugin} changed, but {plugin}/{MANIFEST} is still version {old}. "
                "Bump its version, or `claude plugin update` keeps the old copy. "
                "(Tests and the plugin's README.md alone don't need a bump.)"
            )
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    bad = problems(sys.argv[1])
    for b in bad:
        print(b)
    sys.exit(1 if bad else 0)
