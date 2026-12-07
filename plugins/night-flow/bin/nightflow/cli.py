"""night-flow: run a reviewed queue of GitHub issues to merged code on a night branch.

  night-flow setup            once, from a Claude session: install the short `night-flow` command
  night-flow start [--cap N] [--resume]
                              run tonight's queue as a new night (from the target repo's
                              checkout); --resume continues the latest night that was cut off;
                              --cap N runs at most N tickets at once, whatever the config says
  night-flow check            what would stop a night here, or might hurt it, without starting one
  night-flow config           print the settings a night would run on, each with its source
  night-flow config set K V   set one for this repo, in ~/.night-flow/<owner>-<repo>/config.json
  night-flow review [night]   review a night's branch again and fix what it finds (default: the latest night)
  night-flow report [night]   print a night's report (default: the latest night)
  night-flow clean [night]    after the morning: delete a finished night's files but its report

The script decides (next ticket, how many, rebase, push, merge, stop); a fresh
`claude -p` per ticket writes the code. See the plugin README.
"""

import contextlib
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

from .core import PLUGIN, QUEUE_LIMIT, Stopped, now, run, try_run
from .github import PLAIN, ci_workflows, gh, gh_json, merge_methods, ruleset_checks
from .night import Night
from .preflight import (
    assigned_elsewhere,
    baseline_line,
    no_ci_lines,
    stop_lines,
    unmerged_nights,
    warning_lines,
)
from .report import render_report
from .report_html import write_html
from .settings import (
    ignored_files,
    load_config,
    repo_dir,
    set_setting,
    settings_file,
    settings_lines,
    test_command,
)
from .workspace import (
    clean_night,
    latest_night,
    need_repo,
    new_night_id,
    repo_name,
    repo_top,
    state_root,
    unfinished_night,
)

# what a night reads of its repo, in one `gh repo view`: its name and the merge methods it allows
REPO_FIELDS = (
    "nameWithOwner,defaultBranchRef,rebaseMergeAllowed,squashMergeAllowed,mergeCommitAllowed"
)


def start_night(date=None, cap=None, resume=False):
    """Read what a night needs from git and GitHub, then build it: the Night itself reads
    nothing from the network. `date`: that night (`review`). Else a fresh night with its own
    id, or with `resume` the latest night that was cut off, after midnight too."""
    top = repo_top()
    os.chdir(top)
    info = gh_json("repo", "view", "--json", REPO_FIELDS)
    repo = info["nameWithOwner"]
    root = repo_dir(Path.home(), repo)
    cut = None if date else unfinished_night(root)
    continued = None
    if resume:
        if not cut:
            sys.exit("night-flow: no night was cut off; `night-flow start` starts a new one")
        date = continued = cut
    elif not date:
        date = new_night_id(root, now().date())
        if cut:
            print(
                f"night-flow: the night {cut} was cut off; `night-flow start --resume` continues "
                f"it. Starting a new night, {date}.",
                flush=True,
            )
    cfg, sources = load_config(top, Path.home(), cap, repo, ruleset_checks(repo, f"night/{date}"))
    return Night(repo, date, cfg, sources, merge_methods(info), continued, default_branch(info))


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
        sys.exit(f"night-flow: no version in {TARGET}; claude plugin install night-flow@agent-flows")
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
    print(f"Installed {dest}. Start a night with `night-flow start` from the root of the repo.")
    if str(dest.parent) not in path.split(os.pathsep):
        print(
            "~/.local/bin is not on your PATH. Add this line to your shell's startup file "
            '(~/.zshrc on a Mac), then open a new terminal:\n  export PATH="$HOME/.local/bin:$PATH"'
        )
    return 0


def keep_awake(platform=sys.platform, popen=subprocess.Popen):
    """On a Mac, keep it from idle sleep for as long as this process runs. Elsewhere, or
    without `caffeinate`, do nothing."""
    if platform != "darwin":
        return
    with contextlib.suppress(OSError):
        popen(["caffeinate", "-i", "-w", str(os.getpid())])


def main(argv):
    try:
        return command(argv)
    except (KeyboardInterrupt, Stopped):  # outside a night's handler: before it starts, a report
        print("\nStopped by you.")
        return 130


def start_args(args):
    """`night-flow start [--cap N] [--resume]`: (N or None, resume). Exit on anything else."""
    args, resume = list(args), "--resume" in args
    if "--new" in args:  # before 0.4.20 a cut-off night was continued unless --new
        sys.exit("night-flow: every start is a new night now; `--resume` continues a cut-off one")
    if resume:
        args.remove("--resume")
    if not args:
        return None, resume
    if len(args) == 2 and args[0] == "--cap" and re.fullmatch(r"[1-9][0-9]*", args[1]):
        return int(args[1]), resume
    sys.exit(
        "night-flow: usage: night-flow start [--cap N] [--resume], N a whole number, 1 or more"
    )


def config(args):
    """`night-flow config`: print the settings and where each comes from. `night-flow config
    set KEY VALUE`: write one to this repo's file under ~/.night-flow."""
    top, home = repo_top(), Path.home()
    try:
        repo = repo_name()
    except RuntimeError as e:
        sys.exit(f"night-flow: can't read the GitHub repo: {e}")
    if args[:1] == ["set"]:
        if len(args) != 3:
            sys.exit("night-flow: usage: night-flow config set KEY VALUE (null removes KEY)")
        print(set_setting(settings_file(home, repo), args[1], args[2]))
        return 0
    if args:
        sys.exit("night-flow: usage: night-flow config [set KEY VALUE]")
    base = f"night/{datetime.date.today().isoformat()}"
    cfg, sources = load_config(top, home, None, repo, ruleset_checks(repo, base))
    print("\n".join(settings_lines(cfg, sources, repo)))
    for line in ignored_files(top, home, repo):
        print(f"WARNING: {line}")
    found = test_command(top)
    if cfg["gates"]:
        tests = f"the gates: {', '.join(cfg['gates'])}"
    elif found:
        tests = f"{found[0]} (from {found[1]})"
    else:
        tests = "nothing found, so such a PR never merges; set `gates`"
    print(f"a PR with no CI runs here instead: {tests}")
    return 0


def check():
    """`night-flow check`: the stops and warnings `night-flow start` would give, without
    starting a night. Prep runs it. Exit 1 if the night would stop (#112)."""
    top = repo_top()
    info = gh_json("repo", "view", "--json", REPO_FIELDS)
    repo, default = info["nameWithOwner"], default_branch(info)
    day = datetime.date.today().isoformat()
    base = f"night/{day}"
    cfg, _ = load_config(top, Path.home(), None, repo, ruleset_checks(repo, base))
    stops = stop_lines(repo, base, f"night-start-{day}", default, PLAIN, run)
    workflows = ci_workflows(repo)
    found = test_command(top)
    if cfg["gates"]:
        tests = (list(cfg["gates"]), "gates")
    else:
        tests = ([found[0]], found[1]) if found else ([], None)
    stop, no_ci = no_ci_lines(workflows, cfg, tests)
    stops += [stop] if stop else []
    try_run("git", "fetch", "origin")  # the default branch and the earlier night branches
    warnings = warning_lines(base, default, workflows, run) + ([no_ci] if no_ci else [])
    warnings += unmerged_nights(default, base, PLAIN, run)
    warnings += ignored_files(top, Path.home(), repo)
    queue = gh_json(
        "issue",
        "list",
        "--state",
        "open",
        "--label",
        cfg["label"],
        "--json",
        "number,assignees",
        "--limit",
        str(QUEUE_LIMIT),
    )
    if any(i.get("assignees") for i in queue):
        warnings += assigned_elsewhere(queue, gh("api", "user", "--jq", ".login"))
    for line in stops:
        print(f"STOP: {line}")
    for line in warnings:
        print(f"WARNING: {line}")
    tests_line = baseline_line(top, default, cfg, workflows)
    if tests_line:
        print(tests_line)
    if not stops:
        print(f"ready: a night would start from {default}")
    return 1 if stops else 0


def command(argv):
    cmd = argv[1] if len(argv) >= 2 else None
    if cmd == "setup":
        return setup(PLUGIN, Path.home(), os.environ.get("PATH", ""))
    if cmd in ("start", "review", "report", "config", "clean", "check"):
        need_repo(cmd)
    if cmd == "start":
        cap, resume = start_args(argv[2:])
        keep_awake()
        return start_night(cap=cap, resume=resume).run()
    if cmd == "clean":
        night = latest_night(argv[2] if len(argv) > 2 else None)
        print(clean_night(state_root() / night))
        return 0
    if cmd == "config":
        return config(argv[2:])
    if cmd == "check":
        return check()
    if cmd == "review":
        night = start_night(latest_night(argv[2] if len(argv) > 2 else None))
        try:
            night.protection()
            night.review()
        except (KeyboardInterrupt, Stopped):
            return night.stopped_by_you()
        print(render_report(night.state))
        write_html(night.state)
        return 0
    if cmd == "report":
        state = state_root() / latest_night(argv[2] if len(argv) > 2 else None)
        print(render_report(state))
        page = write_html(state)
        if page:
            print(f"\nPage: {page}")
        return 0
    print(__doc__)
    return 2
