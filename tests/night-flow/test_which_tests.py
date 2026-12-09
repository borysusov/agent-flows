"""Which files hold tests: the one test-path rule (#101, #321, #386)."""

import unittest

from fake_repo import GO_DJANGO_JEST_TEST_PATHS
from fakes import nf


class TestFiles(unittest.TestCase):
    """The one rule for a file that holds tests, or the support they share (#321)."""

    def test_test_files_and_their_support_files_are_tests(self):
        for path in (
            "test/app.test.js",
            "src/sum.spec.ts",
            "pkg/test_sum.py",
            "conftest.py",
            "pkg/conftest.py",
            "playwright.config.ts",
            "web/vitest.config.mts",
            "jest.config.js",
            "cypress.config.ts",
            "cypress/support/commands.js",
            "fixtures/users.json",
            "src/__fixtures__/page.html",
            "src/__mocks__/api.js",
            *GO_DJANGO_JEST_TEST_PATHS,
        ):
            self.assertTrue(nf.is_test(path), path)

    def test_code_and_other_config_are_not(self):
        for path in (
            "app.js",
            "src/contest.py",
            "app/mytests.py",
            "src/snapshot.ts",
            "vite.config.ts",
            "package.json",
            "src/testing.js",
            ".github/workflows/ci.yml",
            "dist/app_1.0_amd64.snap",  # a Snapcraft package, no snapshot
            "app.snap",
        ):
            self.assertFalse(nf.is_test(path), path)


if __name__ == "__main__":
    unittest.main()
