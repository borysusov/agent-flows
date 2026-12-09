"""Finding and stopping the processes an agent run started."""

import contextlib
import os
import signal
import subprocess
import time
from pathlib import Path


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
