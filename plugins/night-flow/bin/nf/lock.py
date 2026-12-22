"""The lock that lets one night-flow command that changes things run per repo at a time. The
operating system holds it for the running process, so it ends with that process however it ends;
Python opens the file so that no child, such as an agent's server, inherits it."""

import contextlib
import fcntl

from .outside import Stop

LOCK = "running.lock"  # in the folder of the repo's nights; its text names the running night


@contextlib.contextmanager
def held(folder, repo):
    """Hold the lock of `repo`, whose nights are in `folder`; Stop, naming the night that runs,
    when another command holds it."""
    path = folder / LOCK
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file = open(path, "a+")  # noqa: SIM115  (the `with file` below closes it)
    except OSError as e:
        raise Stop(f"can't lock {path}: {e}") from e
    with file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.seek(0)
            night = file.read() or "a night still in its start checks"
            raise Stop(f"{night} is running on {repo}: wait for its end, or stop it") from None
        except OSError as e:  # a disk without locks
            raise Stop(f"can't lock {path}: {e}") from e
        file.truncate(0)
        yield


def running(folder, night_id):
    """Whether the night `night_id` runs now: a command holds the lock in its name."""
    try:
        with open(folder / LOCK) as file:
            try:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)  # let go as the file closes
            except BlockingIOError:
                return file.read() == named(night_id)
    except OSError:  # no lock yet, or a disk without locks, where no night runs
        pass
    return False


def named(night_id):
    return f"night {night_id}"


def name(folder, night_id):
    """Say in the held lock's file which night runs, for the command it refuses."""
    (folder / LOCK).write_text(named(night_id))
