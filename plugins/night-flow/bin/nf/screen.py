"""The live screen on a terminal: a frame of the night's events redrawn about ten times a
second, then the terminal given back with a short summary of how the night ended."""

import shutil
import threading
import time

from . import frame

EVERY = 0.1  # seconds between two frames
SMALLEST = (60, 20)  # columns and rows: on a smaller terminal, the plain event lines
SPINNER = frame.SPINNER
OWN, BACK = "\x1b[?1049h\x1b[?25l", "\x1b[?25h\x1b[?1049l"  # a screen of its own; given back
HOME, CLEAR_LINE, CLEAR_REST = "\x1b[H", "\x1b[K", "\x1b[J"


def terminal_size():
    return tuple(shutil.get_terminal_size((0, 0)))


def wanted(out, env, size=terminal_size):
    """Whether `out` gets the live screen: a terminal, not dumb, not CI, big enough."""
    if not out.isatty() or env.get("TERM") == "dumb" or env.get("CI"):
        return False
    cols, rows = size()
    return cols >= SMALLEST[0] and rows >= SMALLEST[1]


class Screen:
    """The live screen on `out`, a terminal whose `size()` gives its columns and rows, on the
    clock `now`; redrawn every `every` seconds by a thread of its own (None: by draw() alone).
    `see` takes each of the night's events, `say` each other line, printed once it closes."""

    def __init__(self, out, size=terminal_size, now=time.time, every=EVERY):
        self.out, self.size, self.now, self.every = out, size, now, every
        self.events, self.said, self.lock = [], [], threading.Lock()
        self.since, self.done = now(), threading.Event()
        self.thread = threading.Thread(target=self.redraw, daemon=True)

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    def open(self):
        """Clear the terminal to a screen of its own and draw the first frame at once."""
        self.write(OWN)
        self.draw()
        if self.every:
            self.thread.start()

    def see(self, event):
        with self.lock:
            self.events.append(event)
        self.draw()

    def say(self, line):
        with self.lock:
            self.said.append(line)

    def redraw(self):
        while not self.done.wait(self.every):
            self.draw()

    def draw(self):
        with self.lock:
            if self.done.is_set():
                return
            evs = list(self.events)
            lines = frame.lines(evs, self.now(), self.since, self.size())
            # no newline after the last line: on the terminal's last row it would scroll
            drawn = f"{CLEAR_LINE}\n".join(lines)
            self.out.write(f"{HOME}{drawn}{CLEAR_LINE}{CLEAR_REST}")
            self.out.flush()

    def write(self, text):
        with self.lock:
            self.out.write(text)
            self.out.flush()

    def close(self):
        """Stop the redraws and give the terminal back: its own screen and cursor, then the
        night's summary and the other lines said; once."""
        if self.done.is_set():
            return
        with self.lock:
            self.done.set()
        if self.thread.is_alive():
            self.thread.join()
        self.write(BACK)  # first: a summary that fails still leaves the owner their terminal
        width = min(self.size()[0], frame.WIDTH)
        lines = frame.summary(self.events, self.now(), self.since, width) + self.said
        self.write("".join(f"{x}\n" for x in lines))
