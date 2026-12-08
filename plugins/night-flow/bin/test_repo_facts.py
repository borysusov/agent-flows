"""The repo facts a night reads through GitHub."""

import unittest

from fake_github import FakeGitHub
from fakes import nf


class ProtectionChecks(unittest.TestCase):
    """#106: classic branch protection's required checks count too."""

    PATH = "api repos/o/r/branches/night/2026-12-06/protection/required_status_checks"

    def test_required_checks_from_classic_protection(self):
        body = {"contexts": ["lint"], "checks": [{"context": "e2e", "app_id": 1}]}
        github = FakeGitHub({self.PATH: body})
        self.assertEqual(nf.protection_checks("o/r", "night/2026-12-06", github), ["e2e", "lint"])
        self.assertEqual(github.calls, [tuple(self.PATH.split())])

    def test_no_protection_or_no_rights_is_none(self):
        for err in ("gh: Branch not protected (HTTP 404)", "gh: Not Found (HTTP 404)", "HTTP 403"):
            github = FakeGitHub({self.PATH: RuntimeError(err)})
            self.assertEqual(nf.protection_checks("o/r", "night/2026-12-06", github), [], err)

    def test_any_other_error_is_raised(self):
        github = FakeGitHub({self.PATH: RuntimeError("HTTP 500")})
        with self.assertRaises(RuntimeError):
            nf.protection_checks("o/r", "night/2026-12-06", github)


class MergeMethods(unittest.TestCase):
    def test_merge_methods_from_the_repo(self):
        self.assertEqual(nf.merge_methods({}), ["rebase", "squash", "merge"])
        self.assertEqual(
            nf.merge_methods({"rebaseMergeAllowed": False, "squashMergeAllowed": False}),
            ["merge"],
        )
