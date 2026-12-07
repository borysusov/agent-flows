"""Worktrees, the night's folders, the test guard on the test writer's lines, and the processes an agent run leaves."""

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .core import IMAGES, NIGHT, VENV, run, try_run
from .github import gh_json
from .settings import e2e_ports, repo_dir

NO_BYTECODE = {"PYTHONDONTWRITEBYTECODE": "1"}  # no __pycache__ an agent could commit


def worktree_env(wt, environ=None):
    """What a command in the worktree `wt` runs with, on top of the environment: never the
    owner's active venv, whose packages may import the main checkout's code; once its setup
    made the worktree's own VENV, that venv first on PATH and the worktree's code on
    PYTHONPATH (#116). A None value takes a variable out."""
    environ = os.environ if environ is None else environ
    owner = environ.get("VIRTUAL_ENV")
    path = [
        p
        for p in environ.get("PATH", "").split(os.pathsep)
        if p and not (owner and Path(p) == Path(owner) / "bin")
    ]
    venv = Path(wt) / VENV
    if not (venv / "bin" / "python").exists():
        return {"VIRTUAL_ENV": None, "PATH": os.pathsep.join(path), **NO_BYTECODE}
    # its own code first, also from a test file in a subfolder (src/ for a src layout)
    code = [str(d) for d in (Path(wt), Path(wt) / "src") if d.is_dir()]
    return {
        "VIRTUAL_ENV": str(venv),
        "PATH": os.pathsep.join([str(venv / "bin"), *path]),
        "PYTHONPATH": os.pathsep.join(code),
        **NO_BYTECODE,
    }


PORT_LOCK = threading.Lock()


def free_port(taken):
    """A TCP port free on this machine now and not in `taken` (the ports this night already
    gave out), which it joins: two tickets at once never share one (#130)."""
    with PORT_LOCK:
        while True:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            if port not in taken:
                taken.add(port)
                return port


def setup_env(wt):
    """worktree_env() for `setup`: poetry makes its venv in the worktree, like uv and pip."""
    return {**worktree_env(wt), "POETRY_VIRTUALENVS_IN_PROJECT": "true"}


def port_in_use(port):
    """Whether something on this machine answers on `port` at localhost."""
    for family, kind, proto, _, addr in socket.getaddrinfo(
        "localhost", port, type=socket.SOCK_STREAM
    ):
        with socket.socket(family, kind, proto) as s:
            s.settimeout(0.5)
            if s.connect_ex(addr) == 0:
                return True
    return False


def taken_ports(top):
    """A line for each fixed port in the e2e config under `top` that is in use now: its
    tests would run against whatever listens there, such as the owner's dev server (#226)."""
    return [
        f"port {port} ({name}) is in use on this machine: the e2e tests would run against "
        f"whatever listens there, not this ticket's code. Stop what listens on it, or make "
        f"{name} take its port from PORT"
        for port, name in e2e_ports(top)
        if port_in_use(port)
    ]


def copy_files(top, wt, paths):
    """Copy each of `paths` (the copyFiles setting) from the checkout `top` into the worktree
    `wt`. A path git doesn't ignore would show as a change the agent left, and could be
    committed: it isn't copied. Return a line for each path not copied."""
    left = []
    for rel in paths:
        src, dest = Path(top) / rel, Path(wt) / rel
        if not src.exists():
            left.append(f"{rel} (not in the checkout)")
        elif try_run("git", "check-ignore", "-q", rel, cwd=top).returncode:
            left.append(f"{rel} (git doesn't ignore it)")
        elif src.is_dir():
            shutil.copytree(src, dest, symlinks=True, dirs_exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    return left


def exclude_night_folder():
    """Keep the night's service folder (.night-flow/ in each worktree) out of git, through the
    repo's info/exclude, on every path that makes a worktree for an agent."""
    exclude = Path(run("git", "rev-parse", "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    have = exclude.read_text() if exclude.exists() else ""
    # a Python worktree's venv and bytecode, too (#116)
    for folder in (".night-flow/", f"/{VENV}/", "__pycache__/"):
        if folder not in have.splitlines():
            with open(exclude, "a") as f:
                f.write(f"\n{folder}\n")


def in_night(wt, root):
    """`wt` resolves to a folder inside `root`, the night's own <state>/wt/ (not `root` itself)."""
    wt, root = Path(wt).resolve(), Path(root).resolve()
    return wt != root and root in wt.parents


def close_worktree(wt, root):
    """Remove the worktree at `wt`, and its folder even if git didn't know it as a worktree
    (a leftover of an earlier run). Only inside `root`, the night's own <state>/wt/: any other
    path, such as the checkout itself passed by mistake, is left as it is, by git too."""
    if not in_night(wt, root):
        return
    try_run("git", "worktree", "remove", "--force", str(wt))
    shutil.rmtree(wt, ignore_errors=True)


def open_worktree(wt, root, *add):
    """A fresh worktree at `wt`, inside `root` (`add`: `git worktree add`'s other arguments):
    whatever an earlier run left there goes first, so a stale folder doesn't stop the night."""
    if not in_night(wt, root):
        raise RuntimeError(f"a night's worktree must be inside {root}, not at {wt}")
    close_worktree(wt, root)
    run("git", "worktree", "prune")
    run("git", "worktree", "add", *add[:-1], str(wt), add[-1])


def added_lines(wt, since, until="HEAD"):
    """The test writer's own lines: what the commits `since..until` added, as {file: [block]},
    a block being the lines one diff hunk added, in file order. Blank-only blocks are left out:
    they guard nothing. The script, not an agent, protects exactly these lines (#101)."""
    out = {}
    names = run("git", "diff", "--name-only", "--no-renames", f"{since}..{until}", cwd=wt)
    for name in names.splitlines():
        diff = try_run(
            "git",
            "diff",
            "-U0",
            "--no-color",
            "--no-renames",
            f"{since}..{until}",
            "--",
            name,
            cwd=wt,
        ).stdout
        blocks, block, hunks = [], None, False
        for line in diff.splitlines():
            if line.startswith("@@"):
                hunks, block = True, []
                blocks.append(block)
            elif hunks and line.startswith("+"):
                block.append(line[1:])
        blocks = [trim(b) for b in blocks if any(x.strip() for x in b)]
        if blocks:
            out[name] = blocks
    return out


def trim(block):
    """A block without its blank first and last lines: a reflow of blank lines changes no test."""
    while not block[0].strip():
        block = block[1:]
    while not block[-1].strip():
        block = block[:-1]
    return block


def intact(lines, blocks):
    """Each block is still in `lines`, unchanged and in order: lines added around or between
    them don't matter."""
    at = 0
    for block in blocks:
        n = len(block)
        at = next((i for i in range(at, len(lines) - n + 1) if lines[i : i + n] == block), -1)
        if at < 0:
            return False
        at += n
    return True


def merge_protected(*protected):
    """Several tickets' protected lines as one {file: [block]}."""
    out = {}
    for p in protected:
        for name, blocks in (p or {}).items():
            out.setdefault(name, []).extend(blocks)
    return out


# a file that holds tests, by its path: the report lists edits to such files (#101)
TEST_PATH = re.compile(
    r"(^|/)(tests?|specs?|__tests__|e2e)/|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$", re.I
)


def missing(wt, ref, protected, elsewhere=()):
    """The files whose protected blocks aren't all at commit `ref`, unchanged: each block in its
    own file in order, or (a test moved unchanged, #135) every block found in one of the
    `elsewhere` files."""
    texts = {}

    def lines(name):
        if name not in texts:
            r = try_run("git", "show", f"{ref}:{name}", cwd=wt)
            texts[name] = None if r.returncode else r.stdout.splitlines()
        return texts[name]

    out = []
    for name, kept in protected.items():
        blocks = [list(b) for b in kept]
        own = lines(name)
        if own is not None and intact(own, blocks):
            continue
        if all(any(intact(lines(f) or [], [b]) for f in elsewhere) for b in blocks):
            continue
        out.append(name)
    return out


def broken(wt, since, protected):
    """The one test-guard rule, for every role: the test writer's lines (`protected`, {file:
    [block]}) that were intact at `since` and aren't at HEAD, as one phrase naming their files,
    or "". A test moved unchanged to another file is intact; every other line, in those files
    too, any agent may change (#101, #134, #135)."""
    if not protected:
        return ""
    changed = run("git", "diff", "--name-only", "--no-renames", f"{since}..HEAD", cwd=wt)
    elsewhere = [f for f in changed.splitlines() if f]
    was = set(missing(wt, since, protected, elsewhere))
    files = [f for f in missing(wt, "HEAD", protected, elsewhere) if f not in was]
    if not files:
        return ""
    return f"{', '.join(files)} (lines the test writer wrote were changed or removed)"


def protected_md(protected):
    """.night-flow/protected-tests.md: the test writer's lines no other agent may change."""
    lines = [
        "# The test writer's lines",
        "",
        "Another agent wrote these acceptance tests. The script stops the ticket if any of",
        "these lines is changed or removed. Every other line, in these files too, is yours",
        "to change where the ticket asks for it.",
    ]
    for name, blocks in protected.items():
        lines += ["", f"## {name}", ""]
        for block in blocks:
            lines += ["````", *block, "````"]
    return "\n".join(lines) + "\n"


def stop_agent(p):
    """Stop an agent and everything it started: it runs in a process group of its own."""
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    with contextlib.suppress(subprocess.TimeoutExpired):
        p.wait(5)
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGKILL)  # whatever ignored SIGTERM


RUN_MARK = "NIGHT_FLOW_RUN"  # in each agent run's environment; every process it starts inherits it


def marked(prefix):
    """The pids of processes whose environment has RUN_MARK set to a value starting with
    `prefix`: what an agent run started, also in a session of its own. This user's processes
    only; [] where they can't be read."""
    want, found = f"{RUN_MARK}={prefix}", []
    proc = Path("/proc")
    if proc.is_dir():  # Linux: each process's environment, NUL-separated
        for d in proc.iterdir():
            if not d.name.isdigit():
                continue
            with contextlib.suppress(OSError):
                env = (d / "environ").read_bytes().decode(errors="replace").split("\0")
                if any(e.startswith(want) for e in env):
                    found.append(int(d.name))
    else:  # macOS: `ps -E` adds each process's environment after its command
        try:
            out = subprocess.run(
                ["/bin/ps", "-E", "-ww", "-A", "-o", "pid=,command="],
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            ).stdout
        except OSError:
            out = ""
        for line in out.splitlines():
            pid, _, rest = line.strip().partition(" ")
            if pid.isdigit() and f" {want}" in rest:
                found.append(int(pid))
    return sorted(p for p in found if p != os.getpid())


def stop_marked(prefix):
    """Stop every process marked with `prefix` (TERM, then KILL what is left after 5 s);
    return how many there were."""
    pids = marked(prefix)
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        if not any(running_pid(p) for p in pids):
            break
        time.sleep(0.1)
    for pid in pids:
        if running_pid(pid):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
    return len(pids)


def running_pid(pid):
    """A process that still runs. A child of this one that ended is reaped first, so a
    zombie doesn't count."""
    with contextlib.suppress(ChildProcessError, OSError):
        os.waitpid(pid, os.WNOHANG)
    return alive(pid)


def repo_top():
    """The root folder of the repo the command runs in."""
    return Path(run("git", "rev-parse", "--show-toplevel"))


def need_repo(cmd):
    """Outside a git repo, one line and exit 1, not a traceback."""
    if try_run("git", "rev-parse", "--show-toplevel").returncode:
        sys.exit(f"Run night-flow {cmd} from the root of the repo you want to build")


def repo_name():
    """owner/name of the GitHub repo the command runs in."""
    return gh_json("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]


def state_root():
    return repo_dir(Path.home(), repo_name())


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


def latest_night(date=None):
    root = state_root()
    found = nights(root)
    date = date or (found[-1] if found else None)
    if not date or not (root / date).exists():
        sys.exit(f"night-flow: no night found in {root}")
    return date


def head(wt):
    return run("git", "rev-parse", "HEAD", cwd=wt)


def alive(pid):
    """A process with this pid runs now (the night that wrote it, unless the pid was reused)."""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True
