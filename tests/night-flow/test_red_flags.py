"""The red flags in a ticket's diff (#420): what the script lists for the ticket review, from
small fixture diffs, one kind at a time."""

import unittest

from fakes import nf

red_flags = nf.red_flags


def changed(path, *lines, new=False, deleted=False):
    """A one-file diff of `path` with these `lines` ("+..." added, "-..." removed)."""
    mode = "new file mode 100644\n" if new else "deleted file mode 100644\n" if deleted else ""
    return (
        f"diff --git a/{path} b/{path}\n{mode}--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n"
        + "".join(f"{line}\n" for line in lines)
    )


class Configs(unittest.TestCase):
    def test_a_changed_lint_config_is_a_red_flag(self):
        diff = changed(".eslintrc.json", '-  "ban-ts-comment": "error"', '+  "x": "off"')
        self.assertEqual(
            red_flags(diff), ["`.eslintrc.json`: changes a lint, type-check, test or CI config"]
        )

    def test_each_kind_of_check_config_is_one(self):
        for path in (
            "eslint.config.mjs",
            "web/tsconfig.json",
            "tsconfig.base.json",
            "ruff.toml",
            "mypy.ini",
            "setup.cfg",
            ".flake8",
            "pytest.ini",
            "jest.config.js",
            "vitest.config.ts",
            "playwright.config.ts",
            ".github/workflows/ci.yml",
            ".pre-commit-config.yaml",
            "biome.json",
        ):
            with self.subTest(path):
                self.assertEqual(len(red_flags(changed(path, "+x"))), 1)

    def test_a_config_that_is_also_a_test_file_is_one_red_flag_the_configs(self):
        # #452: playwright.config.ts is both; one flag per file, and the config's wins
        diff = changed("playwright.config.ts", "-  retries: 0,", "+  retries: 3,")
        self.assertEqual(
            red_flags(diff),
            ["`playwright.config.ts`: changes a lint, type-check, test or CI config"],
        )

    def test_a_file_with_several_reasons_is_one_red_flag(self):
        diff = changed("ruff.toml", "-select = ['E']", "+# noqa", "+ignore = ['E']")
        self.assertEqual(
            red_flags(diff), ["`ruff.toml`: changes a lint, type-check, test or CI config"]
        )

    def test_code_and_docs_are_not(self):
        self.assertEqual(
            red_flags(changed("src/app.ts", "+x = 1") + changed("README.md", "+a")), []
        )


class DisableComments(unittest.TestCase):
    def test_each_new_disable_comment_is_a_red_flag_naming_its_line(self):
        for line in (
            "// @ts-ignore",
            "// @ts-expect-error",
            "// @ts-nocheck",
            "/* eslint-disable no-console */",
            "x = 1  # noqa: E501",
            "y = f()  # type: ignore",
            "it.skip('works', () => {})",
            "test.only('works', () => {})",
            "describe.skip('suite', () => {})",
            "@pytest.mark.skip",
            "@unittest.skip('later')",
            "@Disabled",
            '@Disabled("flaky")',
            "@Ignore",
            '[Ignore("later")]',
        ):
            with self.subTest(line):
                flags = red_flags(changed("src/a.ts", "+" + line))
                self.assertEqual(flags, [f"`src/a.ts`: adds `{line}`"])

    def test_a_disable_comment_the_diff_only_moves_is_not(self):
        diff = changed("src/a.ts", "-  // @ts-ignore", "+// @ts-ignore")
        self.assertEqual(red_flags(diff), [])

    def test_a_removed_disable_comment_is_not(self):
        self.assertEqual(red_flags(changed("src/a.ts", "-// @ts-ignore")), [])


class WeakenedTests(unittest.TestCase):
    def test_a_deleted_existing_test_file_is_a_red_flag(self):
        diff = changed("tests/test_app.py", "-def test_x(): pass", deleted=True)
        self.assertEqual(red_flags(diff), ["`tests/test_app.py`: deletes an existing test file"])

    def test_removed_or_changed_lines_of_an_existing_test_are_one(self):
        diff = changed("src/app.test.ts", "-  expect(x).toBe(2)", "+  expect(x).toBeTruthy()")
        self.assertEqual(
            red_flags(diff), ["`src/app.test.ts`: removes or changes 1 line of an existing test"]
        )

    def test_lines_only_added_to_an_existing_test_are_not(self):
        self.assertEqual(red_flags(changed("src/app.test.ts", "+  expect(y).toBe(3)")), [])

    def test_a_line_re_added_unchanged_is_not_removed(self):
        # #452: appending to a file with no newline at its end removes and re-adds its last line
        diff = changed(
            "src/app.test.ts",
            "-})",
            "\\ No newline at end of file",
            "+})",
            "+it('sums', () => {",
            "+})",
        )
        self.assertEqual(red_flags(diff), [])

    def test_content_lines_that_look_like_headers_are_lines(self):
        # #484 L3: a removed SQL comment "-- x" reads "--- x" in the diff
        diff = changed("tests/test_db.py", "--- the row count", "+# the row count")
        self.assertEqual(
            red_flags(diff), ["`tests/test_db.py`: removes or changes 1 line of an existing test"]
        )

    def test_a_new_test_file_is_not(self):
        self.assertEqual(
            red_flags(changed("tests/test_new.py", "+def test_y(): pass", new=True)), []
        )


class SameNightTests(unittest.TestCase):
    """#437: a test is existing by what it was at the night's start; one an earlier ticket of
    the night added or extended is still a red flag, by its own words."""

    TONIGHT = "removes or changes 1 line of a test an earlier ticket added tonight"

    def flags(self, diff):
        start = {"src/app.test.ts": ["it('a')", "  expect(x).toBe(2)"]}  # the tests at the start
        return red_flags(diff, lambda path: start.get(path, []))

    def test_changed_lines_of_a_test_added_tonight_are_its_own_red_flag(self):
        diff = changed("src/new.test.ts", "-  expect(y).toBe(1)", "+  expect(y).toBe(2)")
        self.assertEqual(
            self.flags(diff),
            [f"`src/new.test.ts`: {self.TONIGHT}"],
        )

    def test_a_deleted_test_file_added_tonight_is_one_too(self):
        diff = changed("src/new.test.ts", "-it('y')", deleted=True)
        self.assertEqual(
            self.flags(diff), ["`src/new.test.ts`: deletes a test an earlier ticket added tonight"]
        )

    def test_changed_lines_an_earlier_ticket_added_to_an_existing_test_are_tonights(self):
        diff = changed("src/app.test.ts", "-  expect(z).toBe(9)", "+  expect(z).toBe(8)")
        self.assertEqual(
            self.flags(diff),
            [f"`src/app.test.ts`: {self.TONIGHT}"],
        )

    def test_a_changed_line_from_the_nights_start_is_an_existing_test(self):
        diff = changed("src/app.test.ts", "-  expect(x).toBe(2)", "+  expect(x).toBeTruthy()")
        self.assertEqual(
            self.flags(diff), ["`src/app.test.ts`: removes or changes 1 line of an existing test"]
        )


class Handoff(unittest.TestCase):
    def test_the_review_gets_them_numbered_with_what_to_do(self):
        text = nf.red_flags_md(["`a`: x", "`b`: y"])
        self.assertIn("1. `a`: x\n2. `b`: y\n", text)
        self.assertIn("redFlags", text)

    def test_no_flags_no_handoff(self):
        self.assertIsNone(nf.red_flags_md([]))
