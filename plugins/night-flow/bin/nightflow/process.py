"""Running commands: a git lock, no prompt, a time limit, tries again on a network drop, a
failed command's error, and the clock tests replace."""

import contextlib
import datetime
import os
import shlex
import signal
import subprocess
import threading
import time

from .core import GH_BACKOFF, GH_TRIES, MAX_WAIT, NETWORK_GIT, SIGNED_OUT, TRANSIENT
from .kinds import StopKind
from .stops import CommandFailed, GitHubError, NetworkError, NightStop, Reason, Stopped

GIT_LOCK = threading.Lock()  # one local git command at a time: worktrees share refs
# one network git command at a time: two fetches race on the same remote ref. Its own lock,
# so a call waiting on GitHub holds up no local git command (#464)
NETWORK_GIT_LOCK = threading.Lock()
CALL_LIMIT = 10 * 60  # a gh or git call is stopped after this: nothing waits forever (#464)
# no gh or git call can wait on a person: no credential prompt, a tool's CI mode (#464)
NO_PROMPT = {"CI": "1", "GIT_TERMINAL_PROMPT": "0"}
# the output the script parses, whatever the owner's git config says (#474, #484 L4): no
# color codes, the a/ and b/ prefixes, paths as they are, not quoted octal escapes, and no
# signature lines in a log
GIT_PINNED = (
    "-c", "log.showSignature=false",
    "-c", "color.ui=never",
    "-c", "color.diff=never",
    "-c", "color.grep=never",
    "-c", "diff.noprefix=false",
    "-c", "diff.mnemonicPrefix=false",
    "-c", "diff.srcPrefix=a/",
    "-c", "diff.dstPrefix=b/",
    "-c", "core.quotePath=false",
)  # fmt: skip
# the git commands that print a diff: the owner's external diff or textconv would print
# something else in its place
GIT_DIFFS = ("diff", "diff-tree", "log", "show")


def pinned(cmd):
    """The git command `cmd` (git, its subcommand, its arguments) with GIT_PINNED, and a diff
    git prints itself."""
    tools = ("--no-ext-diff", "--no-textconv") if cmd[1:2] and cmd[1] in GIT_DIFFS else ()
    return ("git", *GIT_PINNED, *cmd[1:2], *tools, *cmd[2:])


def _exec(cmd, cwd, shell, env=None):
    # `env` adds to the environment; a None value takes that variable out
    if not shell:
        env = {**NO_PROMPT, "GIT_SSH_COMMAND": _promptless_ssh(cmd, cwd), **(env or {})}
    env = {k: v for k, v in {**os.environ, **env}.items() if v is not None} if env else None
    if shell or cmd[0] != "git":
        r = _call(cmd, cwd, shell, env)
    else:
        with NETWORK_GIT_LOCK if online(cmd) else GIT_LOCK:  # online() reads the subcommand
            r = _call(pinned(cmd), cwd, shell, env)
    if r.returncode in (-signal.SIGINT, 128 + signal.SIGINT):
        raise Stopped  # Ctrl+C reached this command too: not a failure of the ticket
    return r


class _Calls:
    """The gh and git calls running now, each in a process group of its own, so a time limit
    stops what a call started (a hook, ssh) too. The terminal's Ctrl+C no longer reaches
    them: stop() does, for the night."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = set()  # the Popen of each call running
        self.stopped = set()  # the ones stop() stopped: Ctrl+C, not a failure

    def stop(self):
        with self.lock:
            for p in self.running:
                self.stopped.add(p)
                _signal_group(p, signal.SIGINT)


CALLS = _Calls()


def stop_calls():
    """Ctrl+C: stop every gh and git call running now, as the terminal's Ctrl+C would."""
    CALLS.stop()


def _call(cmd, cwd, shell, env):
    """Run `cmd` with no stdin for at most CALL_LIMIT seconds; its output decoded with any
    byte that isn't UTF-8 replaced (#466). One that ran over is killed with everything it
    started and fails as timed out. A setup string from the owner's config runs through the
    shell on purpose."""
    with subprocess.Popen(  # noqa: S603
        cmd,
        cwd=cwd,
        env=env,
        shell=shell,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    ) as p:
        with CALLS.lock:
            CALLS.running.add(p)
        try:
            out, err = p.communicate(timeout=CALL_LIMIT)
        except subprocess.TimeoutExpired:
            _kill_group(p)
            out, err = _left_output(p)
            err += f"\ntimed out: ran over {CALL_LIMIT // 60} minutes and was stopped"
        except BaseException:  # Ctrl+C on this thread
            _kill_group(p)
            raise
        finally:
            with CALLS.lock:
                CALLS.running.discard(p)
                stopped = p in CALLS.stopped
                CALLS.stopped.discard(p)
    return subprocess.CompletedProcess(cmd, -signal.SIGINT if stopped else p.returncode, out, err)


def _left_output(p):
    """What the killed `p` wrote, unless something it started holds its pipes open."""
    try:
        return p.communicate(timeout=KILLED_OUTPUT_WAIT)
    except subprocess.TimeoutExpired:
        p.stdout.close()
        p.stderr.close()
        p.wait()
        return "", ""


def _promptless_ssh(cmd, cwd):
    """The owner's ssh command (as git picks it), told never to ask: a passphrase or host key
    prompt fails at once instead of waiting (#464). ssh reads an option's name in any case.
    Only a network git call reads the repo's core.sshCommand; no other call uses ssh."""
    ssh = os.environ.get("GIT_SSH_COMMAND")
    if not ssh and os.environ.get("GIT_SSH"):
        ssh = shlex.quote(os.environ["GIT_SSH"])
    if not ssh and cmd[0] == "git" and online(cmd):
        found = _call(("git", "config", "--get", "core.sshCommand"), cwd, False, None)
        ssh = found.stdout.strip() if found.returncode == 0 else ""
    return f"{ssh or 'ssh'} -o batchmode=yes" if openssh(ssh) else ssh


PUTTY = ("plink", "tortoiseplink", "putty")  # ssh tools that take no OpenSSH `-o` option


def openssh(ssh):
    """Whether the ssh command `ssh` (none: git's `ssh`) is OpenSSH, by GIT_SSH_VARIANT or
    else its program's name, as git tells them apart."""
    variant = os.environ.get("GIT_SSH_VARIANT", "auto").lower()
    try:
        words = shlex.split(ssh or "")
    except ValueError:  # a quote left open: git's shell would fail on it too
        words = ssh.split()
    name = os.path.basename(words[0]).lower() if words else "ssh"
    return variant == "ssh" or (variant == "auto" and not name.startswith(PUTTY))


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
    _signal_group(p, signal.SIGKILL)


def _signal_group(p, sig):
    """Send `sig` to the process group `p` leads: it and everything it started."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(p.pid, sig)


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


FAILED_LENGTH = 300  # the most characters of a failed command's message (#449)


def named(cmd):
    """A command's first words, its tool and subcommand, up to its first flag: `gh pr create`,
    `git push`. No word that could be a value, such as a branch or a title (#449)."""
    words = [str(cmd[0])]
    for word in map(str, cmd[1 : 3 if cmd[0] == "gh" else 2]):
        if word.startswith("-"):
            break
        words.append(word)
    return " ".join(words)


def failed(cmd, err):
    """The error for a command that failed: a NetworkError when it talks to GitHub and the
    network is why; a NightStop when gh is no longer signed in, since every later call would
    fail too; else a GitHubError for gh (#447). Its message is the command's name and the
    end of `err`, at most FAILED_LENGTH characters: never an argument's value, such as a PR
    body, which would fill the log, the report and the stop comment (#449)."""
    head = f"{named(cmd)} failed: "
    text = head + err[len(head) - FAILED_LENGTH :]
    if online(cmd) and TRANSIENT.search(err):
        return NetworkError(text)
    if cmd[0] == "gh" and SIGNED_OUT.search(err):
        return NightStop(
            Reason(StopKind.GITHUB, f"gh isn't signed in, run `gh auth login`: {text}")
        )
    return GitHubError(text) if cmd[0] == "gh" else CommandFailed(text, err)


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
