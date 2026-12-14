"""night-flow's package, in layers (CODING-STANDARDS.md): basics at the top, then folder/,
git/, github/, agent/, report/, flows/, night/. `bin/night-flow` runs nightflow.cli.main.

Every module's names are here, as nf.<name>, and each module too (nf.process): the tests
and their patches reach them that way."""

from .agent import (
    agent_command,
    agent_launch,
    agent_output,
    agent_processes,
    agent_run,
    agent_step,
    brief,
    findings,
    steps,
)
from .agent.agent_command import *
from .agent.agent_launch import *
from .agent.agent_output import *
from .agent.agent_processes import *
from .agent.agent_run import *
from .agent.agent_step import *
from .agent.brief import *
from .agent.findings import *
from .agent.steps import (
    build,
    ci_fix,
    night_fix,
    night_review,
    rebase,
    review_fix,
    test_answer,
    test_writer,
    ticket_review,
)
from .cli import *
from .core import *
from .flows import (
    ci_wait,
    fix_budget,
    flow,
    merge_flow,
    night_pr,
    review_flow,
    second_try,
    ticket_branch,
    ticket_files,
    ticket_flow,
)
from .flows.ci_wait import *
from .flows.fix_budget import *
from .flows.flow import *
from .flows.merge_flow import *
from .flows.night_pr import *
from .flows.review_flow import *
from .flows.second_try import *
from .flows.ticket_branch import *
from .flows.ticket_files import *
from .flows.ticket_flow import *
from .folder import follow_ups, kept_work, night_files, night_folder, night_log, tickets, timeline
from .folder.follow_ups import *
from .folder.kept_work import *
from .folder.night_files import *
from .folder.night_folder import *
from .folder.night_log import *
from .folder.tickets import *
from .folder.timeline import *
from .git import (
    diff_text,
    existing_lines,
    git_reads,
    half_done,
    held_changes,
    protected_lines,
    red_flags,
    stale_docs,
    timeouts,
    which_tests,
    worktrees,
)
from .git.diff_text import *
from .git.existing_lines import *
from .git.git_reads import *
from .git.half_done import *
from .git.held_changes import *
from .git.protected_lines import *
from .git.red_flags import *
from .git.stale_docs import *
from .git.timeouts import *
from .git.which_tests import *
from .git.worktrees import *
from .github import github, issues, landed, outage, preflight, repo_facts, repo_rules
from .github.github import *
from .github.issues import *
from .github.landed import *
from .github.outage import *
from .github.preflight import *
from .github.repo_facts import *
from .github.repo_rules import *
from .kinds import *
from .night import cleanup, night, night_open, night_queue, night_stops, nights, queue_rules, say
from .night.cleanup import *
from .night.night import *
from .night.night_open import *
from .night.night_queue import *
from .night.night_stops import *
from .night.nights import *
from .night.queue_rules import *
from .night.say import *
from .process import *
from .report import board, end_report, night_pr_body, report, report_gaps, report_html, view
from .report.board import *
from .report.end_report import *
from .report.night_pr_body import *
from .report.report import *
from .report.report_gaps import *
from .report.report_html import *
from .report.view import *
from .settings import *
from .stops import *
from .text import *
