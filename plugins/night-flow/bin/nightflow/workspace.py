"""Worktrees, the night's folders, the test guard on the test writer's lines, a calm machine, and the processes an agent run leaves."""

import contextlib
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

from .core import NIGHT, VENV, elapsed, run, try_run
from .github import gh_json
from .settings import repo_dir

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


CALM_LOAD = 0.5  # 1-minute load per CPU above which the machine is busy


CALM_POLL = 30  # seconds between readings while a solo ticket waits for a calm machine


CALM_SAMPLE = 60  # seconds between readings while a solo ticket runs


def machine_reading():
    """The machine now: 1-minute load, CPUs, and on macOS the CPU speed limit (`pmset -g
    therm`, 100 when not throttled, None where it isn't shown), a recorded thermal warning
    level and low power mode (#102). Tests replace it with fake readings."""
    reading = {"load": round(os.getloadavg()[0], 2), "cpus": os.cpu_count() or 1}
    reading.update(speed=None, warning=0, lowPower=False)
    if sys.platform == "darwin":
        therm = try_run("pmset", "-g", "therm").stdout
        m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", therm)
        reading["speed"] = int(m.group(1)) if m else None
        m = re.search(r"warning level\s*(?:is|set to|=|:)\s*(\d+)", therm, re.I)
        reading["warning"] = int(m.group(1)) if m else 0
        power = try_run("pmset", "-g").stdout
        reading["lowPower"] = bool(re.search(r"lowpowermode\s+1", power))
    return reading


def throttled(r):
    """Why the machine runs slower than it can (heat, low power mode), or None."""
    why = []
    if r.get("speed") is not None and r["speed"] < 100:
        why.append(f"CPU speed limited to {r['speed']}%")
    if r.get("warning"):
        why.append(f"thermal warning level {r['warning']}")
    if r.get("lowPower"):
        why.append("low power mode on")
    return ", ".join(why) or None


def busy(r):
    """Why the machine isn't calm enough to measure timing on (load or throttling), or None."""
    load = f"load {r['load']:.1f} on {r['cpus']} CPUs" if r["load"] > CALM_LOAD * r["cpus"] else ""
    return ", ".join(x for x in (load, throttled(r)) if x) or None


def calm_text(calm):
    """A solo ticket's machine, in one line for its PR body and the report, or ""."""
    if not calm:
        return ""
    worst = calm.get("worst") or {}
    if calm.get("busy") or calm.get("throttled"):
        why = "; ".join(x for x in (calm.get("busy"), calm.get("throttled")) if x)
        return (
            f"Timing measured while busy: {why} (worst load {worst.get('load', 0):.1f} on "
            f"{worst.get('cpus', '?')} CPUs). Compare its numbers side by side, not on their own."
        )
    waited = f" after a {elapsed(calm['waited'])} wait" if calm.get("waited") else ""
    return (
        f"Timing ran on a calm machine{waited} (worst load {worst.get('load', 0):.1f} on "
        f"{worst.get('cpus', '?')} CPUs, no throttling)."
    )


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


# what a cleaned night keeps: the report, its page, and the morning's notes and risk split
KEPT = ("report.md", "report.html", "morning.md", "morning-risk.md")


def clean_night(state):
    """After the morning: a night's folder keeps only its report (and the morning's risk split).
    Its worktrees go through git first (inside its own wt/ only); a stopped ticket's local branch stays."""
    if not (state / "report.md").exists():
        sys.exit(f"night-flow: {state} has no report yet; it isn't finished, so nothing is removed")
    folder = state / "wt"
    if folder.is_dir():
        for wt in sorted(folder.iterdir()):
            close_worktree(wt, folder)
        try_run("git", "worktree", "prune")
    for f in state.iterdir():
        if f.name not in KEPT:
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    return f"removed the night's files from {state}; kept {', '.join(k for k in KEPT if (state / k).exists())}"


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
