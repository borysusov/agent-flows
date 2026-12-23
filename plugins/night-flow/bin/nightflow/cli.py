"""night-flow: run a reviewed queue of GitHub issues to merged code on a night branch.

  night-flow setup --v1           once, from a Claude session: install the short `night-flow`
                                  command
  night-flow start --v1 [--cap N] [--resume]
                                  run tonight's queue as a new night (from the target repo's
                                  checkout); --resume continues the latest night that was cut
                                  off; --cap N runs at most N tickets at once (default 3).
                                  A new night first deletes reviewed nights beyond the last 5.
                                  Neither a new night nor --resume starts while the latest
                                  night still runs.
  night-flow check                what would stop a night here, or might hurt it, without
                                  starting one
  night-flow config --v1          print the settings a night would run on, each with its
                                  source, and the other lockfiles, at the root and below it
  night-flow config --v1 set K V  set one for this repo, in
                                  ~/.night-flow/<owner>-<repo>/config.json
  night-flow cost                 what this repo's last 3 finished nights cost
  night-flow review --v1 [night]  review a night's branch again and fix what it finds
                                  (default: the latest night)
  night-flow report --v1 [night]  print a night's report (default: the latest night)
  night-flow clean [night]        by hand: delete a finished night's files but its report

The script decides (next ticket, how many, rebase, push, merge, stop); a fresh
`claude -p` per ticket writes the code. See the plugin README.
"""

import contextlib
import datetime
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from . import process, settings
from .core import CAP, PLUGIN
from .folder.night_files import read_night
from .folder.night_folder import NightFolder
from .folder.tickets import Tickets
from .git import worktrees
from .github.github import GitHub
from .github.preflight import PreflightOf, run_preflight
from .github.repo_facts import merge_methods, ruleset_checks
from .night import nights
from .night.night import Night, NightStart
from .night.nights import (
    clean_night,
    drop_old_nights,
    latest_night,
    new_night_id,
    night_names,
    unfinished_line,
    unfinished_night,
)
from .report.report import render_report
from .report.report_html import write_html
from .settings import (
    ignored_files,
    lockfiles_below,
    other_lockfiles_lines,
    repo_dir,
    root_lockfiles,
    set_setting,
    settings_file,
    settings_lines,
)
from .stops import Stopped

# what a night reads of its repo, in one `gh repo view`: its name and the merge methods it allows
REPO_FIELDS = (
    "nameWithOwner,defaultBranchRef,rebaseMergeAllowed,squashMergeAllowed,mergeCommitAllowed"
)


def start_night(github, date=None, cap=None, resume=False):
    """Read what a night needs from git and GitHub, then build it: the Night itself reads
    nothing from the network. `date`: that night (`review`). Else a fresh night with its own
    id, or with `resume` the latest night that was cut off, after midnight too. Exit if the
    latest night still runs, from its preflight on: it is not cut off, and a second night would
    take its tickets."""
    try:
        return open_night(github, date, cap, resume)
    except nights.NightRunning as e:
        sys.exit(str(e))


def open_night(github, date, cap, resume):
    """start_night() without its exit: raise NightRunning when the latest night still runs."""
    top = worktrees.repo_top()
    os.chdir(top)
    info = github.json("repo", "view", "--json", REPO_FIELDS)
    repo = info["nameWithOwner"]
    root = repo_dir(Path.home(), repo)
    # the latest night still runs, even before its snapshot: it is not cut off, and a second
    # night would build the same tickets (#384)
    if not date:
        for latest in night_names(root)[-1:]:
            nights.check_not_running(nights.results_of(root / latest), latest)
    cut = None if date else unfinished_night(root)
    continued = None
    if resume:
        if not cut:
            sys.exit("night-flow: no night was cut off; `night-flow start --v1` starts a new one")
        date = continued = cut
    elif not date:
        gone = drop_old_nights(root)
        if gone:
            s = "s" if len(gone) > 1 else ""
            print(f"night-flow: deleted {len(gone)} old night{s}: {', '.join(gone)}", flush=True)
        date = new_night_id(root, process.now().date())
        if cut:
            print(
                f"night-flow: the night {cut} was cut off; `night-flow start --v1 --resume` "
                f"continues it. Starting a new night, {date}.",
                flush=True,
            )
    cfg, sources = settings.load_config(
        top, Path.home(), repo, ruleset_checks(repo, f"night/{date}", github)
    )
    methods, default = merge_methods(info), default_branch(info)
    return Night.open(repo, date, cfg, sources, methods, NightStart(continued, default, cap or CAP))


def default_branch(info):
    """The repo's default branch, from `gh repo view`: each night starts from it. Exit if
    GitHub doesn't say (#112)."""
    name = (info.get("defaultBranchRef") or {}).get("name")
    if not name:
        sys.exit(
            "night-flow: can't read the repo's default branch from GitHub; check "
            "`gh repo view --json defaultBranchRef`"
        )
    return name


VERSION = r"\d+(\.\d+)*"  # a version folder in the plugin cache, e.g. 0.2.0


LAUNCHER_MARK = "# written by `night-flow setup`"


LAUNCHER = """
import os
import re
import sys
from pathlib import Path

if VERSIONED:  # the newest version folder in the plugin cache, so a plugin update needs no setup
    found = [
        p
        for p in Path(TARGET).iterdir()
        if re.fullmatch(VERSION, p.name) and (p / "bin" / "night-flow").is_file()
    ]
    if not found:
        sys.exit(
            f"night-flow: no version in {TARGET}; "
            "claude plugin install night-flow@agent-flows"
        )
    plugin = max(found, key=lambda p: [int(x) for x in p.name.split(".")])
else:  # a plugin outside the cache, e.g. a checkout of agent-flows
    plugin = Path(TARGET)
exe = str(plugin / "bin" / "night-flow")
os.execv(sys.executable, [sys.executable, exe, *sys.argv[1:]])
"""


def setup(plugin, home, path):
    """Write the `night-flow` launcher to ~/.local/bin; return the exit code. `plugin` is this
    plugin's folder, `path` the PATH to check."""
    dest = home / ".local" / "bin" / "night-flow"
    if dest.exists() and LAUNCHER_MARK not in dest.read_text(errors="ignore"):
        print(f"night-flow: {dest} is not night-flow's launcher; move it, then run setup again")
        return 1
    versioned = re.fullmatch(VERSION, plugin.name) is not None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        f"#!/usr/bin/env python3\n{LAUNCHER_MARK}: runs the newest installed night-flow\n"
        f"TARGET = {str(plugin.parent if versioned else plugin)!r}\n"
        f"VERSIONED = {versioned}\nVERSION = {VERSION!r}\n{LAUNCHER}"
    )
    dest.chmod(0o755)
    print(f"Installed {dest}.")
    if str(dest.parent) not in path.split(os.pathsep):
        print(
            "~/.local/bin is not on your PATH. Add this line to your shell's startup file "
            '(~/.zshrc on a Mac), then open a new terminal:\n  export PATH="$HOME/.local/bin:$PATH"'
        )
    # a terminal opened before setup may not find the short command, even on Linux where a new
    # login shell's PATH has ~/.local/bin (#296)
    print(
        "Start a night with `~/.local/bin/night-flow start --v1` from the root of the repo; "
        "the short `night-flow start --v1` works in a new terminal."
    )
    return 0


def keep_awake(platform=sys.platform, popen=subprocess.Popen):
    """On a Mac, keep it from idle sleep for as long as this process runs. Elsewhere, or
    without `caffeinate`, do nothing."""
    if platform != "darwin":
        return
    with contextlib.suppress(OSError):
        popen(["caffeinate", "-i", "-w", str(os.getpid())])


def quiet_output():
    """Send what the script still prints to /dev/null: its terminal is gone, and a write to it
    would fail before the night stops cleanly."""
    null = os.open(os.devnull, os.O_WRONLY)
    for fd in (1, 2):
        os.dup2(null, fd)
    os.close(null)


def hang_up_as_ctrl_c(night):
    """Closing the terminal or dropping SSH (SIGHUP) stops `night` as Ctrl+C does (#499):
    each agent runs in a session of its own, so the hang-up never reaches it. Under `nohup`,
    which ignores it, it stays ignored; Windows has no SIGHUP."""
    hup = getattr(signal, "SIGHUP", None)
    if hup is None or signal.getsignal(hup) is signal.SIG_IGN:
        return

    def hung_up(signum, frame):
        signal.signal(hup, signal.SIG_IGN)  # a closing terminal often sends a second one
        night.hung_up = True
        quiet_output()
        raise KeyboardInterrupt  # the Ctrl+C path: agents and calls stopped, the night resumable

    signal.signal(hup, hung_up)


def main(argv):
    try:
        return command(argv, GitHub())
    except (KeyboardInterrupt, Stopped):  # outside a night's handler: before it starts, a report
        print("\nStopped by you.")
        return 130


def start_args(args):
    """`night-flow start [--cap N] [--resume]`: (N or None, resume). Exit on anything else."""
    args, resume = list(args), "--resume" in args
    if resume:
        args.remove("--resume")
    if not args:
        return None, resume
    if len(args) == 2 and args[0] == "--cap" and re.fullmatch(r"[1-9][0-9]*", args[1]):
        return int(args[1]), resume
    sys.exit(
        "night-flow: usage: night-flow start --v1 [--cap N] [--resume], N a whole number, 1 or more"
    )


def config(github, args):
    """`night-flow config`: print the settings and where each comes from. `night-flow config
    set KEY VALUE`: write one to this repo's file under ~/.night-flow."""
    top, home = worktrees.repo_top(), Path.home()
    try:
        repo = nights.repo_name(github)
    except RuntimeError as e:
        sys.exit(f"night-flow: can't read the GitHub repo: {e}")
    if args[:1] == ["set"]:
        if len(args) != 3:
            sys.exit("night-flow: usage: night-flow config --v1 set KEY VALUE (null removes KEY)")
        print(set_setting(settings_file(home, repo), args[1], args[2]))
        return 0
    if args:
        sys.exit("night-flow: usage: night-flow config --v1 [set KEY VALUE]")
    base = f"night/{datetime.date.today().isoformat()}"
    root = root_lockfiles(top)  # once: `setup` comes from the first, the lines list the rest
    cfg, sources = settings.load_config(top, home, repo, ruleset_checks(repo, base, github), root)
    others = other_lockfiles_lines(root, lockfiles_below(top))
    print("\n".join(settings_lines(cfg, sources, repo) + others))
    for line in ignored_files(top, home, repo):
        print(f"WARNING: {line}")
    return 0


def check(github):
    """`night-flow check`: the stops and warnings `night-flow start` would give, without
    starting a night. Prep runs it. Exit 1 if the night would stop (#112)."""
    top = worktrees.repo_top()
    info = github.json("repo", "view", "--json", REPO_FIELDS)
    repo, default = info["nameWithOwner"], default_branch(info)
    day = datetime.date.today().isoformat()
    base = f"night/{day}"
    cfg, _ = settings.load_config(top, Path.home(), repo, ruleset_checks(repo, base, github))
    of = PreflightOf(repo, day, default, cfg, merge_methods(info), top, Path.home())
    found = run_preflight(of, github, process.run)
    stops, warnings = found.stops, found.warnings
    for line in found.machine:
        print(line)
    for line in stops:
        print(f"STOP: {line}")
    for line in warnings:
        print(f"WARNING: {line}")
    if not stops:
        print(f"ready: a night would start from {default}")
    return 1 if stops else 0


def past_costs(root, last=3):
    """`night-flow cost`: one line per finished night (it has report.md), the last `last`:
    its date, the cost of all its agent runs and its ticket count. Prep's likely cost (#264)."""
    done = [n for n in night_names(root) if NightFolder(root / n).finished()][-last:]
    lines = []
    for name in done:
        t = read_night(root / name)
        total, count = sum(r.cost for r in t.runs), len(t.results)
        lines.append(f"{name}: ${total:.2f} for {count} ticket{'' if count == 1 else 's'}")
    return lines


def command(argv, github):
    """Run the command `argv` names (see the module docstring); return its exit code."""
    cmd = argv[1] if len(argv) >= 2 else None
    if cmd == "setup":
        return setup(PLUGIN, Path.home(), os.environ.get("PATH", ""))
    if cmd not in IN_A_REPO:
        print(__doc__)
        return 2
    worktrees.need_repo(cmd)
    return IN_A_REPO[cmd](github, argv[2:])


def start_command(github, args):
    """`night-flow start`: run tonight's queue as a night."""
    cap, resume = start_args(args)
    keep_awake()
    night = start_night(github, cap=cap, resume=resume)
    hang_up_as_ctrl_c(night)
    return night.run()


def clean_command(github, args):
    """`night-flow clean`: delete a finished night's files but its report."""
    print(
        clean_night(nights.nights_folder(github) / latest_night(github, args[0] if args else None))
    )
    return 0


def cost_command(github, args):
    """`night-flow cost`: what this repo's last finished nights cost; with none, no estimate: a
    worst case read like one (#423)."""
    lines = past_costs(nights.nights_folder(github)) or ["no finished nights yet, so no estimate"]
    for line in lines:
        print(line)
    return 0


def review_command(github, args):
    """`night-flow review`: review a night's branch again and fix what it finds. A night
    with nothing merged has nothing to review: no agent runs, as at the night's end (#292). A
    cleaned night has no record of what merged, so it is reviewed as before."""
    date = latest_night(github, args[0] if args else None)
    folder = NightFolder(nights.nights_folder(github) / date)
    if folder.results.exists() and not Tickets.read(folder.results).numbers("merged"):
        print("night-flow: nothing merged that night, nothing to review")
        return 0
    night = start_night(github, date)
    hang_up_as_ctrl_c(night)
    try:
        night.parts.opener.protection()
        night.parts.flow.night_review()
    except (KeyboardInterrupt, Stopped):
        return night.stopped_by_you()
    print(render_report(night.folder.path))
    write_html(night.folder.path)
    return 0


def report_command(github, args):
    """`night-flow report`: print a night's report."""
    folder_path = nights.nights_folder(github) / latest_night(github, args[0] if args else None)
    unfinished = unfinished_line(folder_path)
    if unfinished:
        print(unfinished)
    print(render_report(folder_path))
    page = write_html(folder_path)
    if page:
        print(f"\nPage: {page}")
    return 0


# the commands that run in a repo's checkout: name -> the function that runs it on its arguments
IN_A_REPO = {
    "start": start_command,
    "review": review_command,
    "report": report_command,
    "config": config,
    "clean": clean_command,
    "check": lambda github, args: check(github),
    "cost": cost_command,
}
