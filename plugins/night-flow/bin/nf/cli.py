"""The command line: start a night, or resume one; print a night's report; review a
night again; show or set the settings; install the launcher."""

import contextlib
import datetime
import os
import signal
import subprocess
import sys
from pathlib import Path

from . import config, lock, night, report, screen
from .agent import PLUGIN
from .github import GitHub
from .outside import Outside, Stop

USAGE = """usage, from a checkout of the repo:
  night-flow start [--resume]        run tonight's queue; --resume: the latest night, cut off
  night-flow report [<night>]        a night's report (default: the latest night)
  night-flow review [<night>]        review an ended night again and land a fix of it
  night-flow config [set KEY VALUE]  the settings, or set one (null removes it)
  night-flow setup                   once: install the short `night-flow` command"""
LAUNCHER_MARK = "# written by `night-flow setup`"
LAUNCHER = f"""#!/usr/bin/env python3
{LAUNCHER_MARK}: runs the newest night-flow installed beside {{plugin}}
import os, re, sys
from pathlib import Path

plugin = Path({{plugin!r}})
if re.fullmatch(r"\\d+(\\.\\d+)*", plugin.name):  # in the plugin cache: its newest version
    found = [p for p in plugin.parent.iterdir() if (p / "bin" / "night-flow").is_file()]
    found = [p for p in found if re.fullmatch(r"\\d+(\\.\\d+)*", p.name)] or [plugin]
    plugin = max(found, key=lambda p: [int(x) for x in p.name.split(".")])
exe = str(plugin / "bin" / "night-flow")
os.execv(sys.executable, [sys.executable, exe, *sys.argv[1:]])
"""


def checkout(outside):
    """The root of the checkout the command runs in; Stop outside one."""
    return Path(outside.call("git", ["rev-parse", "--show-toplevel"], check=True).strip())


def github_of(outside, home):
    """gh's repo, and its folder under `home`: its settings and its nights."""
    github = GitHub(outside)
    github.repo = github.view()["nameWithOwner"]
    return github, night.nights(github, home)


def keep_awake():
    """On a Mac, no idle sleep while this process runs; elsewhere, or without caffeinate, none."""
    if sys.platform == "darwin":
        with contextlib.suppress(OSError):
            subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])  # noqa: S603, S607


def hang_up_as_ctrl_c():
    """A closed terminal or a dropped SSH (SIGHUP) stops the night as Ctrl+C does, so it can be
    resumed; under nohup it stays ignored."""
    hup = getattr(signal, "SIGHUP", None)
    if hup is None or signal.getsignal(hup) is signal.SIG_IGN:
        return

    def hung_up(signum, frame):
        signal.signal(hup, signal.SIG_IGN)  # a closing terminal often sends a second one
        null = os.open(os.devnull, os.O_WRONLY)  # the terminal is gone: a print would fail
        for fd in (1, 2):
            os.dup2(null, fd)
        raise KeyboardInterrupt

    signal.signal(hup, hung_up)


def start(outside, home, args):
    """Start or resume a night: on a terminal big enough, on the live screen, shown before
    the first outside call and given back however the command ends; else in plain lines. One
    that finds another running on the repo is refused before it writes or sends anything."""
    if args not in ([], ["--resume"]):
        return usage()
    shown = screen.Screen(sys.stdout) if screen.wanted(sys.stdout, os.environ) else None
    with shown or contextlib.nullcontext():
        top = checkout(outside)
        keep_awake()
        hang_up_as_ctrl_c()
        where = (datetime.date.today().isoformat(), home)
        say, see = (shown.say, shown.see) if shown else (print, None)
        github, folder = github_of(outside, home)
        with lock.held(folder, github.repo):
            return night.start(outside, top, where, say, args == ["--resume"], see)


def unended(github, home, folder):
    """The report's first line for the night in `folder`, which hasn't ended: whether it still
    runs or was cut off, by the repo's lock, and how to go on."""
    night_id = folder.name[3:]
    if lock.running(folder.parent, night_id):
        return f"The night {night_id} is still running: this report is partial."
    if folder != night.night_folder(github, home):
        return f"The night {night_id} was cut off, and a later one started: it can't be resumed."
    if "opened" not in night.said(folder):
        return f"The night {night_id} was cut off before it opened: start a new one."
    return f"The night {night_id} was cut off: `night-flow start --resume` continues it."


def one_night(args):
    """Whether `args` name a night or none: more, or a flag, is a mistake."""
    return not args or (len(args) == 1 and not args[0].startswith("-"))


def report_command(outside, home, args):
    """Print a night's report.md, made again from its events; first, for one that hasn't ended,
    whether it still runs."""
    if not one_night(args):
        return usage()
    checkout(outside)
    github, _ = github_of(outside, home)
    folder = night.night_folder(github, home, *args)
    if "ended" not in night.said(folder):
        print(f"{unended(github, home, folder)}\n")
    print(report.write(folder))
    return 0


def review(outside, home, args):
    if not one_night(args):
        return usage()
    top = checkout(outside)
    keep_awake()
    hang_up_as_ctrl_c()
    github, folder = github_of(outside, home)
    with lock.held(folder, github.repo):
        return night.review(outside, top, home, *args)


def config_command(outside, home, args):
    top = checkout(outside)
    _, folder = github_of(outside, home)
    if args[:1] == ["set"] and len(args) == 3:
        print(config.put(folder, args[1], args[2]))
    elif args:
        return usage()
    else:
        print("\n".join(config.lines(folder) + config.to_move(top, folder)))
    return 0


def setup(outside, home, args):
    """Write the launcher ~/.local/bin/night-flow, which runs this plugin's newest version;
    never over a file that isn't one."""
    dest = home / ".local" / "bin" / "night-flow"
    if args:
        return usage()
    if dest.exists() and LAUNCHER_MARK not in dest.read_text(errors="ignore"):
        raise Stop(f"{dest} isn't night-flow's launcher: move it, then run setup again")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(LAUNCHER.format(plugin=str(PLUGIN)))
    dest.chmod(0o755)
    print(f"Installed {dest}: `night-flow start` from a repo's checkout starts a night.")
    return 0


COMMANDS = {
    "start": start,
    "report": report_command,
    "review": review,
    "config": config_command,
    "setup": setup,
}


def usage():
    print(USAGE, file=sys.stderr)
    return 2


def command(argv, outside, home):
    """Run the command `argv` names through `outside`, for the owner whose home is `home`;
    return its exit code. A Stop says its words and exits 1; Ctrl+C before a night, 130."""
    words = [w for w in argv[1:] if w != "--v2"]  # an old habit: it does nothing now
    if not words or words[0] not in COMMANDS:
        return usage()
    try:
        return COMMANDS[words[0]](outside, home, words[1:])
    except Stop as e:
        print(f"night-flow {words[0]}: {e.words}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped by you.", file=sys.stderr)
        return night.INTERRUPTED


def main(argv):
    """Run `argv` (["night-flow", <command>, ...]); return the exit code."""
    return command(argv, Outside(), Path.home())
