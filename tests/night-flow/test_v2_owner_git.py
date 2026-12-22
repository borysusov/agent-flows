"""The owner's own machine can't break a night of the new code: bytes that aren't UTF-8 in a
diff or a git file, the owner's git hooks, and the owner's diff tools and git settings."""

import subprocess
import unittest

from fake_outside import night_v2, ticket_prs
from fake_repo import LATIN_1, git, hostile_config, owner_diff_tools, write
from fake_team import DONE, FakeTeam
from test_v2_landing import moves_night


class Reading(FakeTeam):
    """The FakeTeam, but it keeps the diff.patch each ticket review reads."""

    def __init__(self, **how):
        super().__init__(**how)
        self.read = []

    def job(self, asked):
        if asked.kind == "ticket-review":
            self.read.append((asked.worktree / ".night-flow" / "diff.patch").read_text("utf-8"))
        return super().job(asked)


def merged(test, night):
    test.assertEqual(night.code, 0, night.report)
    test.assertTrue(all(pr["merged"] for pr in ticket_prs(night.world)), night.report)
    waits = [line for line in night.lines if " waiting" in line]
    test.assertEqual(waits, [])  # no call failed and was tried again


class OddBytes(unittest.TestCase):
    def test_a_diff_that_is_not_utf_8_goes_through_a_whole_night(self):
        team = Reading(code={1: {"data/names.csv": LATIN_1}})
        night = night_v2(self, team=team)
        merged(self, night)
        self.assertIn("+caf\ufffd;cr\ufffdme\n", team.read[0])
        held = subprocess.run(
            ["git", "show", "night/2026-12-21:data/names.csv"],
            cwd=night.root / "origin",
            capture_output=True,
            check=True,
        ).stdout
        self.assertEqual(held, LATIN_1)

    def test_an_exclude_file_that_is_not_utf_8_keeps_its_bytes(self):
        def setup(world, top, fake):
            (top / ".git" / "info" / "exclude").write_bytes(LATIN_1)

        night = night_v2(self, setup=setup)
        merged(self, night)
        exclude = (night.top / ".git" / "info" / "exclude").read_bytes()
        self.assertTrue(exclude.startswith(LATIN_1), exclude)
        self.assertIn(b"\n.night-flow/\n", exclude)


class Hooked(FakeTeam):
    """The FakeTeam, but its test agent then commits as a real one does: plain git, in its run's
    environment. `said`: what that git answered."""

    def tests(self, asked):
        super().tests(asked)
        write(asked.worktree, {"note.txt": "a note\n"})
        for words in (["add", "note.txt"], ["commit", "-qm", "a note"]):
            self.said = subprocess.run(
                ["git", *words],
                cwd=asked.worktree,
                env=asked.env,
                capture_output=True,
                text=True,
                check=False,
            )
        (asked.worktree / "note.txt").unlink()
        git("reset", "-q", cwd=asked.worktree)
        return DONE


class OwnerHooks(unittest.TestCase):
    def test_failing_hooks_dont_touch_the_scripts_git_and_still_run_for_an_agent(self):
        team = Hooked()
        night = night_v2(self, team=team, setup=lambda w, top, f: hostile_config(top, "hooks"))
        merged(self, night)
        self.assertEqual(team.said.returncode, 1)
        self.assertIn("hook: this needs a terminal", team.said.stderr)
        config = git("config", "--get-all", "core.hooksPath", cwd=night.top).splitlines()
        self.assertEqual(len(config), 1)  # the owner's alone: none was written
        self.assertTrue(config[0].endswith("owner-git"), config)

    def test_a_failing_pre_rebase_hook_and_gpg_dont_stop_the_scripts_rebase(self):
        def setup(world, top, fake):
            hostile_config(top, "hooks", "gpgsign")
            moves_night({"src/other.js": "export const other = 1\n"}, strict=True)(world, top, fake)

        night = night_v2(self, setup=setup)
        merged(self, night)
        self.assertTrue([x for x in night.lines if " rebased" in x])


class OwnerDiffs(unittest.TestCase):
    """The ticket's code is Python, which the owner's diff tools print as OWNER."""

    def read(self, setup, files=None, code="T1 = 1\n"):
        team = Reading(code={1: {"src/t1.py": code}})
        merged(self, night_v2(self, team=team, setup=setup, files=files))
        return team.read

    def test_diff_external_and_textconv_dont_change_the_diff_a_review_reads(self):
        (diff,) = self.read(lambda world, top, fake: owner_diff_tools(top))
        self.assertIn("+T1 = 1\n", diff)
        self.assertNotIn("OWNER", diff)

    def test_nor_the_range_diff_a_delta_review_reads_after_a_rebase(self):
        def setup(world, top, fake):
            owner_diff_tools(top)
            moves_night({"src/t1.py": lines + "T1 = 0\n"})(world, top, fake)

        lines = "".join(f"x{i} = {i}\n" for i in range(9))
        _, delta = self.read(setup, {"src/t1.py": lines}, lines + "T1 = 1\n")
        self.assertIn("@@ src/t1.py", delta)
        self.assertIn("-T1 = 0\n", delta)
        self.assertNotIn("OWNER", delta)

    def test_color_and_prefix_settings_dont_change_it_either(self):
        plain = self.read(None)
        self.assertEqual(
            self.read(lambda w, top, f: hostile_config(top, "color", "noprefix")), plain
        )


class OwnerSettings(unittest.TestCase):
    def test_a_file_left_uncommitted_is_seen_though_the_owner_hides_untracked_ones(self):
        class Leaving(FakeTeam):
            def build(self, asked):
                super().build(asked)
                write(asked.worktree, {"left.txt": "left\n"})
                return DONE

        def setup(world, top, fake):
            git("config", "status.showUntrackedFiles", "no", cwd=top)

        night = night_v2(self, team=Leaving(), setup=setup)
        self.assertEqual(night.code, 1)
        self.assertIn("left.txt", night.report)

    def test_the_owners_local_tags_are_not_pushed(self):
        def setup(world, top, fake):
            git("config", "push.followTags", "true", cwd=top)
            git("tag", "-a", "mine", "-m", "mine", cwd=top)

        night = night_v2(self, setup=setup)
        merged(self, night)
        self.assertNotIn("mine", night.world.origin.git("tag").stdout.split())


if __name__ == "__main__":
    unittest.main()
