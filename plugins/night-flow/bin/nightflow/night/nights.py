"""A repo's nights under ~/.night-flow: naming, finding, and cleaning their folders."""

import contextlib
import os
import re
import shutil
import sys
from pathlib import Path

from .. import process
from ..agent import agent_processes
from ..core import NIGHT
from ..folder.night_folder import KEPT, MORNING, NightFolder
from ..folder.tickets import Tickets
from ..git import worktrees
from ..settings import repo_dir


def repo_name(github):
    """owner/name of the GitHub repo the command runs in."""
    return github.json("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]


def nights_folder(github):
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
    taken = {n for n in night_names(root) if n.startswith(day.isoformat())}
    if day.isoformat() not in taken:
        return day.isoformat()
    return f"{day.isoformat()}-{max(night_order(n)[1] for n in taken) + 1}"


def night_names(root):
    """The nights in a repo's folder under ~/.night-flow, oldest first."""
    if not root.exists():
        return []
    found = [d.name for d in root.iterdir() if d.is_dir() and NIGHT_NAME.fullmatch(d.name)]
    return sorted(found, key=night_order)


def unfinished_night(root):
    """The latest night if it started (a snapshot) and never finished (no report.md): cut off
    by a crash, a dead battery or Ctrl+C. None otherwise."""
    found = night_names(root)
    if not found:
        return None
    night = NightFolder(root / found[-1])
    return found[-1] if night.started() and not night.finished() else None


def results_of(folder_path):
    """A night's results.json through Tickets; an unreadable one is none."""
    with contextlib.suppress(OSError, ValueError):
        return Tickets.read(NightFolder(folder_path).results).data
    return {}


def kept_work(root, tonight):
    """{number: record} of the tickets whose work an earlier night than `tonight` kept
    (#448), each by its latest night's record: a later night that ran it decides."""
    latest = {}
    for name in night_names(root):
        if night_order(name) >= night_order(tonight):
            continue
        for k, r in results_of(root / name).items():
            if k != NIGHT:
                latest[k] = r
    return {k: r for k, r in latest.items() if r.get("kept")}


def night_running(results):
    """The pid of a night-flow still running this night (another terminal), or None."""
    pid = results.get(NIGHT, {}).get("pid")
    if not pid or pid == os.getpid() or not agent_processes.alive(pid):
        return None
    r = process.try_run("ps", "-p", str(pid), "-o", "command=")
    return pid if "night-flow" in r.stdout else None  # not a reused pid


class NightRunning(RuntimeError):
    """A night-flow still runs this night (another terminal): a second one would take its
    tickets. Its text is the line the CLI prints as it exits."""

    def __init__(self, date, pid):
        super().__init__(f"night-flow: the night of {date} is still running (pid {pid})")
        self.date, self.pid = date, pid


def check_not_running(results, date):
    """Raise NightRunning when the night `date`, whose results.json is `results`, still runs."""
    pid = night_running(results)
    if pid:
        raise NightRunning(date, pid)


def unfinished_line(folder_path):
    """`night-flow report`'s first line for a night with no end report (#225): it still runs,
    or it was cut off and `--resume` continues it. None for a finished night."""
    if NightFolder(folder_path).finished():
        return None
    pid = night_running(results_of(folder_path))
    if pid:
        return f"{NightRunning(folder_path.name, pid)}; this report is partial: wait for it to end."
    if unfinished_night(folder_path.parent) != folder_path.name:
        return (
            f"night-flow: the night of {folder_path.name} was cut off before its end and can't be "
            "continued: `night-flow start --resume` continues only the latest night, once it "
            "got its queue."
        )
    return (
        f"night-flow: the night of {folder_path.name} was cut off before its end; "
        "`night-flow start --resume` continues it."
    )


def kept_because(folder_path, reviewed=False):
    """Why a night's folder must stay as it is, or None: it has no report yet (still running,
    or cut off and resumable), or a night-flow runs it now (a review). With `reviewed`, also
    when its morning hasn't run (no morning.md)."""
    folder = NightFolder(folder_path)
    if not folder.finished():
        return "it has no report yet; it isn't finished"
    pid = night_running(results_of(folder_path))
    if pid:
        return f"a night-flow runs it now (pid {pid})"
    if reviewed and not folder.has(MORNING):
        return "its morning hasn't run"
    return None


def clean_night(folder_path):
    """After the morning: a night's folder keeps only its report (and the morning's risk split).
    Its worktrees go through git first (inside its own wt/ only); a stopped ticket's local
    branch stays."""
    why = kept_because(folder_path)
    if why:
        sys.exit(f"night-flow: {folder_path}: {why}, so nothing is removed")
    folder = NightFolder(folder_path)
    wts = folder.worktrees
    if wts.is_dir():
        for wt in sorted(wts.iterdir()):
            worktrees.close_worktree(wt, wts)
        process.try_run("git", "worktree", "prune")
    for f in folder_path.iterdir():
        if f.name not in KEPT:
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    kept = ", ".join(k for k in KEPT if folder.has(k))
    return f"removed the night's files from {folder_path}; kept {kept}"


KEEP_NIGHTS = 5  # the nights `start` keeps, to compare or replay


def drop_old_nights(root):
    """`night-flow start`: delete the nights beyond the KEEP_NIGHTS most recent that
    `night-flow clean` would clean and whose morning has run (#207); return their ids."""
    gone = []
    for name in night_names(root)[:-KEEP_NIGHTS]:
        folder_path = root / name
        if kept_because(folder_path, reviewed=True):
            continue
        clean_night(folder_path)  # its worktrees go through git
        shutil.rmtree(folder_path)
        gone.append(name)
    return gone


def latest_night(github, date=None):
    root = nights_folder(github)
    found = night_names(root)
    date = date or (found[-1] if found else None)
    if not date or not (root / date).exists():
        sys.exit(f"night-flow: no night found in {root}")
    return date
