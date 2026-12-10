"""Which files hold tests: the one test-path rule (#101, #321, #386)."""

import shutil
import tempfile
import unittest
from pathlib import Path

from fake_repo import GO_DJANGO_JEST_TEST_PATHS, commit, git, hostile_config, identity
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

    def test_dotnet_xcode_and_junit_layouts_are_tests(self):
        # #475: a .NET test project, an Xcode test target, and their test files
        for path in (
            "MyApp.Tests/CalcTests.cs",
            "src/MyApp.Tests/Helpers/Db.cs",
            "src/MyApp.Test/Db.cs",
            "AppTests/AppTests.swift",
            "AppUITests/LaunchTests.swift",
            "Sources/FooTests.swift",
            "src/CalcTests.cs",
            "src/main/java/app/CalcTest.java",
            "lib/CalcTests.fs",
            "src/CalcTest.kt",
            "src/CalcTests.scala",
            "AppTests/ViewTests.m",
            "src/test/TestCalc.java",
            "src/TestCalc.cs",
            "src/CalcSpec.kt",
            "src/CalcSpec.scala",
        ):
            self.assertTrue(nf.is_test(path), path)

    def test_names_that_only_contain_test_letters_are_not(self):
        for path in (
            "src/Contests/Entry.cs",
            "src/Latest.swift",
            "app/contests.py",
            "src/Attestation.cs",
            "src/TestimonialCard.tsx",
            # a Test name is the convention only in .NET, Xcode and JVM code (#475)
            "src/ABTest.tsx",
            "src/SpeedTest.swift",
            "lib/BackTest.py",
            "src/ABTest/Variant.ts",
            "src/CalcTests.go",
            "src/CalcTests.rs",
            "src/TestCalc.js",
            "src/CalcSpec.rb.txt",
        ):
            self.assertFalse(nf.is_test(path), path)


class ChangedFileNames(unittest.TestCase):
    """#484 L4: a path git would quote (non-ASCII, a quote mark) reads as it is, whatever the
    owner's core.quotePath says."""

    NAMES = ("tests/caf\u00e9.test.js", 'tests/say "hi".test.js')

    def setUp(self):
        identity(self)
        self.wt = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)
        git("init", "-q", cwd=self.wt)
        hostile_config(self.wt, "quotepath")
        commit(self.wt, {n: "it('a')\n" for n in self.NAMES}, "base")
        self.base = git("rev-parse", "HEAD", cwd=self.wt)
        commit(self.wt, {n: "it('b')\n" for n in self.NAMES}, "change")

    def test_edited_tests_names_them_as_they_are(self):
        self.assertEqual(sorted(nf.edited_tests(self.wt, self.base)), sorted(self.NAMES))

    def test_changed_files_names_them_as_they_are(self):
        self.assertEqual(sorted(nf.changed_files(self.wt, self.base)), sorted(self.NAMES))


if __name__ == "__main__":
    unittest.main()
