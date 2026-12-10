"""Running commands: a git lock, tries again on a network drop, a time limit on a setup command,
and the clock tests replace."""

import contextlib
import datetime
import os
import signal
import subprocess
import threading
import time

from .core import GH_BACKOFF, GH_TRIES, MAX_WAIT, NETWORK_GIT, SIGNED_OUT, TRANSIENT
from .kinds import StopKind
from .stops import GitHubError, NetworkError, NightStop, Reason, Stopped

GIT_LOCK = threading.Lock()  # one git command at a time: worktrees share refs


def _exec(cmd, cwd, shell, env=None):
    # `env` adds to the environment; a None value takes that variable out
    env = {k: v for k, v in {**os.environ, **env}.items() if v is not None} if env else None
    if not shell and cmd[0] == "git":
        with GIT_LOCK:
            r = subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, text=True, env=env)  # noqa: S603
    else:
        # a setup string from the owner's config runs through the shell on purpose
        r = subprocess.run(  # noqa: S603
            cmd, check=False, cwd=cwd, capture_output=True, text=True, shell=shell, env=env
        )
    if r.returncode in (-signal.SIGINT, 128 + signal.SIGINT):
        raise Stopped  # Ctrl+C reached this command too: not a failure of the ticket
    return r


COMMAND_LIMIT = 30 * 60  # a setup command is stopped after this (#223)
KILLED_OUTPUT_WAIT = 5  # seconds to read what a stopped command wrote, then give up on the rest


def run_command(cmd, cwd, env=None, limit=None, stopping=lambda: False):
    """Run the shell command `cmd` (the setup command from the config) in `cwd`
    with no stdin, so a test tool's watch mode can't wait for input (#223), `env` added to
    its environment (a None value takes a variable out), for at most `limit` seconds
    (COMMAND_LIMIT). Return (returncode, output); returncode None when it ran over. It runs
    in a process group of its own: when it runs over, or `stopping()` turns true (Ctrl+C),
    it and everything it started are stopped."""
    env = {k: v for k, v in {**os.environ, **(env or {})}.items() if v is not None}
    p = subprocess.Popen(  # noqa: S602  a command from the config runs through the shell
        cmd,
        shell=True,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    end = time.monotonic() + (COMMAND_LIMIT if limit is None else limit)
    try:
        while True:
            try:
                out, _ = p.communicate(timeout=max(0, min(1, end - time.monotonic())))
                return p.returncode, out
            except subprocess.TimeoutExpired:
                if stopping():
                    raise Stopped from None
                if time.monotonic() >= end:
                    break
    except BaseException:  # Ctrl+C on this thread, or the night stopping
        _kill_group(p)
        raise
    _kill_group(p)
    try:
        return None, p.communicate(timeout=KILLED_OUTPUT_WAIT)[0]
    except subprocess.TimeoutExpired as e:  # a server that left the group holds the pipe open
        p.stdout.close()
        p.wait()
        out = e.stdout or ""
        return None, out.decode(errors="replace") if isinstance(out, bytes) else out


def ran_over():
    """The end of a stop reason for a command that ran over COMMAND_LIMIT."""
    return f"ran over {COMMAND_LIMIT // 60} minutes and was stopped"


def _kill_group(p):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGKILL)


def retrying(attempt, what, log=None):
    """Call `attempt` (it returns a CompletedProcess) again while it fails on the network
    (TRANSIENT), at most GH_TRIES times in all, waiting GH_BACKOFF seconds, doubled each time,
    before each new try, with one line to `log` naming `what`. Return the last result."""
    tries = 0
    while True:
        r = attempt()
        tries += 1
        err = (r.stderr or r.stdout or "").strip()
        if not r.returncode or not TRANSIENT.search(err) or tries >= GH_TRIES:
            return r
        seconds = GH_BACKOFF * 2 ** (tries - 1)
        if log:
            log(f"{what} failed ({err[-120:]}), trying again in {seconds} s")
        pause(seconds)


def online(cmd):
    """True for a command that talks to GitHub: gh, or a NETWORK_GIT command."""
    return cmd[0] == "gh" or (cmd[0] == "git" and len(cmd) > 1 and cmd[1] in NETWORK_GIT)


def failed(cmd, err):
    """The error for a command that failed: a NetworkError when it talks to GitHub and the
    network is why; a NightStop when gh is no longer signed in, since every later call would
    fail too; else a GitHubError for gh (#447)."""
    text = f"{' '.join(map(str, cmd))} failed: {err[-500:]}"
    if online(cmd) and TRANSIENT.search(err):
        return NetworkError(text)
    if cmd[0] == "gh" and SIGNED_OUT.search(err):
        return NightStop(
            Reason(StopKind.GITHUB, f"gh isn't signed in, run `gh auth login`: {text}")
        )
    return GitHubError(text) if cmd[0] == "gh" else RuntimeError(text)


def run(*cmd, cwd=None, env=None, strip=True):
    """Run a command; return its output text, stripped unless not `strip`. Throw if it fails.
    `env` adds to its environment."""
    r = _tried(cmd, cwd, env)
    if r.returncode:
        raise failed(cmd, (r.stderr or r.stdout).strip())
    return r.stdout.strip() if strip else r.stdout


def try_run(*cmd, cwd=None, env=None):
    """Run a command; never throw. Return the result (.returncode, .stdout, .stderr).
    One string argument (e.g. `setup` from the config) runs through the shell. A git command
    that talks to GitHub (NETWORK_GIT) is tried again on a network error."""
    return _tried(cmd[0] if len(cmd) == 1 else cmd, cwd, env)


def _tried(cmd, cwd, env):
    """One run of `cmd` (a string runs through the shell); a git command that talks to
    GitHub gets GH_TRIES tries on a network error."""
    shell = isinstance(cmd, str)
    if shell or cmd[0] != "git" or not online(cmd):
        return _exec(cmd, cwd, shell, env)
    return retrying(lambda: _exec(cmd, cwd, False, env), " ".join(cmd[:2]))


def now():
    """The local time; tests replace it with a fake clock."""
    return datetime.datetime.now()


def too_late(at):
    """Why waiting until `at` for a limit to reset would end the night instead (the tail of
    a reason), or None. A wait of up to MAX_WAIT is fine."""
    hours = int(MAX_WAIT.total_seconds() // 3600)
    return f", more than {hours} h away" if at - now() > MAX_WAIT else None


def clock():
    """Seconds for measuring waits; tests replace it with a fake clock."""
    return time.monotonic()


def pause(seconds):
    """Sleep; tests replace it so a wait takes no time."""
    time.sleep(seconds)


class Clock:
    """The clock a wait runs on: now() in seconds, sleep(seconds). Tests give a fake one."""

    def now(self):
        return clock()

    def sleep(self, seconds):
        pause(seconds)
