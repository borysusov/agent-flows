"""What an agent run left running, such as a server: found by the run's mark in its environment,
and stopped. Claude Code starts each command in a session of its own, so no process group of the
run holds it; every process a run starts inherits its environment. On macOS one of the system's own
programs that runs alone, such as `sleep 300 &`, stays: no one can read its environment."""

import contextlib
import os
import signal
import subprocess
import time
from pathlib import Path

MARK = "NIGHT_FLOW_AGENT_RUN"  # each agent run's environment has it, with a value of its own
GRACE = 5  # seconds a process has to end by itself before it is killed
PROC = Path("/proc")


def environments():
    """{pid: the bytes its environment is in} of this user's processes. macOS gives none for the
    programs it comes with, such as /bin/sh and /bin/sleep."""
    if (PROC / "self" / "environ").exists():  # Linux
        found = {}
        for d in PROC.iterdir():
            with contextlib.suppress(OSError):  # it ended, or isn't readable
                if d.name.isdigit() and d.stat().st_uid == os.getuid():
                    found[int(d.name)] = (d / "environ").read_bytes()
        return found
    ps = ["/bin/ps", "-E", "-ww", "-x", "-U", str(os.getuid()), "-o", "pid=,command="]
    out = subprocess.run(ps, capture_output=True, check=False, timeout=30).stdout  # noqa: S603
    return {int(line.split(None, 1)[0]): line for line in out.splitlines()}


def marked(mark):
    """The pids of the run `mark`: each process with the mark, and all in a session with one, as
    only the run can have started that session; none when they can't be looked up."""
    try:
        every = environments()
    except (OSError, ValueError, subprocess.SubprocessError):
        return set()
    want, sessions = f"{MARK}={mark}".encode(), {}
    for pid in every:
        with contextlib.suppress(OSError):  # it ended
            sessions[pid] = os.getsid(pid)
    ours = {s for pid, s in sessions.items() if want in every[pid]} - {os.getsid(0)}
    return {pid for pid, s in sessions.items() if s in ours}


def send(pids, sig):
    for pid in pids:
        with contextlib.suppress(OSError):  # it ended
            os.kill(pid, sig)


def stop(mark):
    """Stop what the run `mark` left running, and kill what is still there after GRACE, or at
    once on Ctrl+C. `mark` is the run's own, unique value, so nothing else has it."""
    try:
        send(marked(mark), signal.SIGTERM)
        until = time.monotonic() + GRACE
        while marked(mark) and time.monotonic() < until:
            time.sleep(0.1)
    finally:
        send(marked(mark), signal.SIGKILL)
