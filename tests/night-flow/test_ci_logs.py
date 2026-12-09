"""The red checks' logs the CI fix gets: each failed job's own log, read by its job id."""

import unittest
from types import SimpleNamespace

from fake_github import FakeGitHub
from fakes import nf


def failed(name, link):
    return {"name": name, "bucket": "fail", "link": link, "actions": True}


def branch(github):
    return nf.TicketBranch(None, github, None, SimpleNamespace(base="night/2026-12-09"))


class FailedLogs(unittest.TestCase):
    def test_each_failed_job_gets_its_own_log_by_job_id(self):
        # a matrix job and a reusable workflow's job: their check names are not the job
        # names a run's log is headed by, so the job id in the link is what finds them
        github = FakeGitHub(
            {
                "run view --job 11 --log-failed": "py39 assert failed",
                "run view --job 12 --log-failed": "lint E501",
            }
        )
        logs = branch(github).failed_logs(
            [
                failed("test (3.9)", "https://github.com/o/r/actions/runs/5/job/11"),
                failed("caller / lint", "https://github.com/o/r/actions/runs/5/job/12"),
            ]
        )
        self.assertEqual(
            logs, [("test (3.9)", "py39 assert failed"), ("caller / lint", "lint E501")]
        )
        self.assertEqual(github.sent("run view 5"), [])  # never the whole run's log

    def test_a_link_with_a_run_and_no_job_reads_the_runs_failed_log(self):
        github = FakeGitHub({"run view 5 --log-failed": "boom"})
        logs = branch(github).failed_logs([failed("test", "https://github.com/o/r/actions/runs/5")])
        self.assertEqual(logs, [("test", "boom")])

    def test_a_check_with_no_actions_run_has_no_log(self):
        github = FakeGitHub()
        logs = branch(github).failed_logs([failed("vercel", "https://vercel.com/x")])
        self.assertEqual(logs, [("vercel", "")])
        self.assertEqual(github.calls, [])

    def test_a_long_log_keeps_its_end(self):
        github = FakeGitHub({"run view --job 11": "a" * 30000 + "END"})
        logs = branch(github).failed_logs(
            [failed("test", "https://github.com/o/r/actions/runs/5/job/11")]
        )
        ((_, log),) = logs
        self.assertEqual(len(log), 20000)
        self.assertTrue(log.endswith("END"))

    def test_two_jobs_of_the_same_name_keep_both_logs(self):
        # two workflows may each have a job named "test"
        github = FakeGitHub({"run view --job 11": "unit failed", "run view --job 21": "e2e failed"})
        logs = branch(github).failed_logs(
            [
                failed("test", "https://github.com/o/r/actions/runs/5/job/11"),
                failed("test", "https://github.com/o/r/actions/runs/6/job/21"),
            ]
        )
        self.assertEqual(logs, [("test", "unit failed"), ("test", "e2e failed")])
