"""A night's end report: what the owner reads once the night's cleanup is done."""

import collections
import shutil

from .. import process
from ..core import NIGHT
from ..folder.follow_ups import follow_up_line, merged_follow_ups
from ..folder.night_files import read_night
from ..github.issues import signed
from ..github.preflight import branch_line, branch_state, night_prs
from .night_pr_body import night_pr_body
from .report import held_line, render_report
from .report_html import write_html
from .view import fit, timer, visible


class EndReport:
    """A night's end, after its cleanup: the night branch's state, then the report files and,
    on a terminal, the night in a box. Given its lines (`say`), its view, GitHub, its folder,
    its settings (a NightOf) and its `board` (the Board, for the box)."""

    def __init__(self, say, view, github, folder, of, board):
        self.say, self.view, self.github, self.folder = say, view, github, folder
        self.of, self.board = of, board

    def branch_state(self, tickets):
        """Record in `tickets` whether the night branch is on the default branch yet, with its
        PR (#120): a merged ticket's issue closes, but its code isn't on the default branch
        until then."""
        if not tickets.numbers("merged"):
            return
        base, default = self.of.base, self.of.default
        try:
            state = branch_state(base, default, night_prs(default, self.github), process.run)
        except RuntimeError as e:
            self.say.log(f"can't tell if {base} is on {default}: {e}")
            return
        tickets.note_night(nightBranch=state)

    def describe(self, tickets):
        """The night PR's description, written from the night's files as it ends (#440); a
        night with no night PR has none to write."""
        url = (tickets.night.get("nightPr") or {}).get("url")
        if url:
            self.github.try_gh("pr", "edit", url, "--body", signed(night_pr_body(self.folder.path)))

    def write(self, tickets, stops):
        """Write the report, print where it is (on a terminal, the night in a box), and
        return the exit code: 1 after any stop, this start's (`stops`) or an earlier start's
        of the same night (in `tickets`)."""
        folder = self.folder
        folder.report.write_text(render_report(folder.path))
        page = write_html(folder.path) or folder.report
        paths = f"Page: {page}\nMarkdown: {folder.report}"
        self.view.close()  # the old screen back: the summary goes below its output (#245)
        # never the full report, piped too: it is in its files (#110)
        if self.view.fancy:  # on a terminal, the night in a box
            width = shutil.get_terminal_size().columns - 1
            night = tickets.data.get(NIGHT) or {}
            t = read_night(folder.path)
            box = summary_box(
                self.board.board(),
                page,
                self.view.style,
                width,
                night_lines(held_line(t.fix, night), night.get("nightBranch")),
                [follow_up_line(f) for f in merged_follow_ups(t.follow)],
            )
            self.view.print("\n" + "\n".join(box))
        self.view.print(f"{paths}\nNext: `/night-flow:morning`")
        return 1 if stops.reasons or tickets.any_stop() else 0


FOLLOW_SHOWN = 5  # follow-ups in the end box; the report lists them all


def night_lines(held, branch):
    """The night's own lines in the end box, each (text, its style names), in order: not to
    merge the night PR yet (`held`, #512), before whether the night branch is on the default
    branch yet (`branch`, its state)."""
    lines = [(held, "red", "bold")] if held else []
    if branch:
        lines.append((branch_line(branch), "green" if branch["merged"] else "yellow"))
    return lines


def summary_box(b, report, st, width, night=(), follow=()):
    """The end of the night in a box: merged and stopped, time and cost, each merged PR's URL,
    each stop with its reason (cut to one line here; in full in the report), the night's own
    lines (`night`: night_lines()), the follow-ups agents found (`follow`, a few, the rest
    counted), the report."""
    counts = collections.Counter(t.state for t in b.tickets)
    left = b.total - counts["merged"] - counts["stopped"]
    done = sorted((t for t in b.tickets if t.state in ("merged", "stopped")), key=lambda t: t.n)
    lines = [
        f"{st('✓', 'green', 'bold')} {counts['merged']} merged   "
        f"{st('✗', 'red', 'bold')} {counts['stopped']} stopped   {left} not done",
        f"{timer(b.took)} · ${b.cost:.2f}",
        *(f"{st('✓', 'green')} #{t.n} {t.pr or t.title}" for t in done if t.state == "merged"),
        *(
            f"{st('✗', 'red')} #{t.n} {' '.join((t.reason or 'stopped').split())}"
            for t in done
            if t.state == "stopped"
        ),
        *(st(f"night stopped: {s}", "red") for s in b.stops),
        *(st(text, *style) for text, *style in night),
        *(f"→ follow-up: {x}" for x in follow[:FOLLOW_SHOWN]),
        *(
            [f"→ and {len(follow) - FOLLOW_SHOWN} more follow-ups in the report"]
            if len(follow) > FOLLOW_SHOWN
            else []
        ),
        f"report: {report}",
    ]
    title = f" night {b.date} "
    inner = min(max(len(title) + 2, *(len(visible(x)) for x in lines)), max(width - 4, 20))
    lines = [fit(x, inner) for x in lines]
    return [
        st("╭─" + title + "─" * (inner + 1 - len(title)) + "╮", "dim"),
        *(st("│ ", "dim") + x + " " * (inner - len(visible(x))) + st(" │", "dim") for x in lines),
        st("╰" + "─" * (inner + 2) + "╯", "dim"),
    ]
