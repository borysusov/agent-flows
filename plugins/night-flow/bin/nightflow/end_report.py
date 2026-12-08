"""A night's end: whether its branch is on the default branch yet, and its report."""

import shutil

from . import process
from .agent_step import follow_up_line, merged_follow_ups
from .core import NIGHT
from .night_folder import read_night
from .preflight import branch_line, branch_state, night_prs
from .report import render_report
from .report_html import write_html
from .view import summary_box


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
            branch = (tickets.data.get(NIGHT) or {}).get("nightBranch")
            follow = [follow_up_line(f) for f in merged_follow_ups(read_night(folder.path).follow)]
            box = summary_box(
                self.board.board(),
                page,
                self.view.style,
                width,
                branch_line(branch) if branch else None,
                follow,
            )
            self.view.print("\n" + "\n".join(box))
        self.view.print(f"{paths}\nNext: `/night-flow:morning`")
        return 1 if stops.reasons or tickets.any_stop() else 0
