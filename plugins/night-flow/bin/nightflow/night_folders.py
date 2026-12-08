"""A repo's night folders under ~/.night-flow: naming, finding, and cleaning them."""

import contextlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

from .agent_processes import alive
from .core import IMAGES, NIGHT
from .process import try_run
from .settings import repo_dir
from .worktrees import close_worktree


def repo_name(github):
    """owner/name of the GitHub repo the command runs in."""
    return github.json("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]


def state_root(github):
    return repo_dir(Path.home(), repo_name(github))


# a night's id and folder: its date, then -2, -3 ... for a later night that day; the repo's
# config.json sits beside
NIGHT_NAME = re.compile(r"\d{4}-\d\d-\d\d(-[1-9]\d*)?")


def night_order(name):
    """Sorts night ids by date, then by their number: 2026-12-06-10 after 2026-12-06-9."""
    day, _, number = name[:10], name[10:11], name[11:]
    return day, int(number or 1)


def new_night_id(root, day):
    """A fresh night's id: the date, or the date and the next free number that day."""
    taken = {n for n in nights(root) if n.startswith(day.isoformat())}
    if day.isoformat() not in taken:
        return day.isoformat()
    return f"{day.isoformat()}-{max(night_order(n)[1] for n in taken) + 1}"


def nights(root):
    """The nights in a repo's folder under ~/.night-flow, oldest first."""
    if not root.exists():
        return []
    found = [d.name for d in root.iterdir() if d.is_dir() and NIGHT_NAME.fullmatch(d.name)]
    return sorted(found, key=night_order)


def unfinished_night(root):
    """The latest night if it started (a snapshot) and never finished (no report.md): cut off
    by a crash, a dead battery or Ctrl+C. None otherwise."""
    found = nights(root)
    if not found:
        return None
    night = root / found[-1]
    return (
        found[-1]
        if (night / "snapshot.json").exists() and not (night / "report.md").exists()
        else None
    )


def night_running(results):
    """The pid of a night-flow still running this night (another terminal), or None."""
    pid = results.get(NIGHT, {}).get("pid")
    if not pid or pid == os.getpid() or not alive(pid):
        return None
    r = try_run("ps", "-p", str(pid), "-o", "command=")
    return pid if "night-flow" in r.stdout else None  # not a reused pid


def unfinished_line(state):
    """`night-flow report`'s first line for a night with no end report (#225): it still runs,
    or it was cut off and `--resume` continues it. None for a finished night."""
    if (state / "report.md").exists():
        return None
    results = {}
    with contextlib.suppress(OSError, ValueError):
        results = json.loads((state / "results.json").read_text())
    pid = night_running(results)
    if pid:
        return (
            f"night-flow: the night of {state.name} is still running (pid {pid}); this report "
            "is partial: wait for it to end."
        )
    if unfinished_night(state.parent) != state.name:
        return (
            f"night-flow: the night of {state.name} was cut off before its end and can't be "
            "continued: `night-flow start --resume` continues only the latest night, once it "
            "got its queue."
        )
    return (
        f"night-flow: the night of {state.name} was cut off before its end; "
        "`night-flow start --resume` continues it."
    )


# what a cleaned night keeps: the report, its page and the images it links, and the morning's
# notes and risk split
KEPT = ("report.md", "report.html", IMAGES, "morning.md", "morning-risk.md")


def kept_because(state, reviewed=False):
    """Why a night's folder must stay as it is, or None: it has no report yet (still running,
    or cut off and resumable), or a night-flow runs it now (a review). With `reviewed`, also
    when its morning hasn't run (no morning.md)."""
    if not (state / "report.md").exists():
        return "it has no report yet; it isn't finished"
    results = {}
    with contextlib.suppress(OSError, ValueError):
        results = json.loads((state / "results.json").read_text())
    pid = night_running(results)
    if pid:
        return f"a night-flow runs it now (pid {pid})"
    if reviewed and not (state / "morning.md").exists():
        return "its morning hasn't run"
    return None


def clean_night(state):
    """After the morning: a night's folder keeps only its report (and the morning's risk split).
    Its worktrees go through git first (inside its own wt/ only); a stopped ticket's local branch stays."""
    why = kept_because(state)
    if why:
        sys.exit(f"night-flow: {state}: {why}, so nothing is removed")
    folder = state / "wt"
    if folder.is_dir():
        for wt in sorted(folder.iterdir()):
            close_worktree(wt, folder)
        try_run("git", "worktree", "prune")
    for f in state.iterdir():
        if f.name not in KEPT:
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    return f"removed the night's files from {state}; kept {', '.join(k for k in KEPT if (state / k).exists())}"


KEEP_NIGHTS = 5  # the nights `start` keeps, to compare or replay


def drop_old_nights(root):
    """`night-flow start`: delete the nights beyond the KEEP_NIGHTS most recent that
    `night-flow clean` would clean and whose morning has run (#207); return their ids."""
    gone = []
    for name in nights(root)[:-KEEP_NIGHTS]:
        state = root / name
        if kept_because(state, reviewed=True):
            continue
        clean_night(state)  # its worktrees go through git
        shutil.rmtree(state)
        gone.append(name)
    return gone


def latest_night(github, date=None):
    root = state_root(github)
    found = nights(root)
    date = date or (found[-1] if found else None)
    if not date or not (root / date).exists():
        sys.exit(f"night-flow: no night found in {root}")
    return date
