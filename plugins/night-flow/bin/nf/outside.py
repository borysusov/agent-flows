"""The one gateway to the world outside night-flow: every gh, git and claude call."""

import contextlib
import os
import signal
import subprocess
import tempfile
import time


class Stop(Exception):
    """A ticket, or the night, ends before it is done; `words` say why, in the failing call's
    own words where a call failed."""

    def __init__(self, words):
        super().__init__(words)
        self.words = words


def run_process(cmd, cwd=None, input=None, env=None):
    """The real adapter: run `cmd` in its own process group, its output in files (a server it
    leaves behind would hold a pipe open), then stop what is left of the group. Return (exit
    code, stdout, stderr)."""
    with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        try:
            p = subprocess.Popen(  # noqa: S603
                cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                text=True,
                start_new_session=True,
            )
        except OSError as e:  # no such program
            return 127, "", str(e)
        p.communicate(input)
        with contextlib.suppress(OSError):  # the group is gone already
            os.killpg(p.pid, signal.SIGTERM)
        out.seek(0)
        err.seek(0)
        return p.returncode, out.read(), err.read()


def words_of(err, out, lines=10):
    """A failed call's own words: the last `lines` of what it printed on stderr, else stdout."""
    text = (err or "").strip() or (out or "").strip()
    return "\n".join(text.splitlines()[-lines:])


class Outside:
    """call() runs one gh, git or claude command through `run` (run_process, or the tests'
    fake) and gives its stdout; a failed one raises Stop with its words. `now` and `sleep` are
    the clock the night's waits run on."""

    def __init__(self, run=run_process, now=time.monotonic, sleep=time.sleep):
        self.run, self.now, self.sleep = run, now, sleep

    def call(self, tool, args, *, cwd=None, input=None, env=None):
        code, out, err = self.run([tool, *map(str, args)], cwd=cwd, input=input, env=env)
        if code:
            raise Stop(words_of(err, out))
        return out
