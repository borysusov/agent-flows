"""Short text for the terminal, comments and the report: cut to length, durations, names and numbers."""

import re


def clip(text, limit=300):
    """The end of `text` in at most `limit` characters, cut at a word or line boundary and
    marked with "…" (#196); one word longer than that is cut where it must be."""
    if len(text) <= limit:
        return text
    cut = text[len(text) - limit + 1 :]
    if not text[-len(cut) - 1].isspace():
        space = re.search(r"\s", cut)
        if space:
            cut = cut[space.end() :]
    return "…" + cut.lstrip()


def names(checks):
    """The `checks`' names, as one line: "test, lint"."""
    return ", ".join(c["name"] for c in checks)


def run_ids(checks):
    """The Actions run ids in the `checks`' links, sorted, each once."""
    return sorted({m for c in checks for m in re.findall(r"/runs/(\d+)", c["link"])})


def elapsed(seconds):
    """How long, for the terminal: "40 s", "9 min", "1 h 5 min"."""
    s = int(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min"


def who(key):
    """A view key or agent's ticket as the terminal names it: "#3", "night", "queue"."""
    return f"#{key}" if isinstance(key, int) else key


def step_name(ticket, kind):
    """An agent's step for the terminal, from its run name `kind`: "ticket review" and
    "night review" by their own names (a run from an older version says just "review"), and
    "CI fix" as its agent's messages say it."""
    if kind == "review":
        return "ticket review" if isinstance(ticket, int) else kind
    return re.sub(r"^ci\b", "CI", kind.replace("-", " "))


def usd(x):
    """A run's cost in dollars; anything that isn't a number counts as 0."""
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def pr_number(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def pr_repo(url):
    """The owner/name of the repo a PR's URL (https://github.com/owner/name/pull/7) is in."""
    return "/".join(url.split("/")[3:5])


def cut(text, n=160):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"
