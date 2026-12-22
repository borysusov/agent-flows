"""The git settings that make night-flow's own git calls the same on every owner's machine. They
go in one call's environment, so no repo's config and no agent's run ever holds them."""

import os

OWN = (
    ("core.hooksPath", os.devnull),  # the owner's hooks may fail or wait on a person
    ("core.fsmonitor", "false"),  # a hook too, when it names a program
    ("commit.gpgsign", "false"),  # gpg would wait on a pinentry no one sees
    ("push.followTags", "false"),  # it would push the owner's local tags
    ("status.showUntrackedFiles", "normal"),  # a file an agent left must show
    ("color.ui", "never"),
    ("color.diff", "never"),
    ("color.status", "never"),
    ("diff.noprefix", "false"),
    ("diff.mnemonicPrefix", "false"),
    ("diff.srcPrefix", "a/"),
    ("diff.dstPrefix", "b/"),
    ("core.quotePath", "false"),  # paths as they are, not octal escapes
)
# range-diff takes no --no-textconv: each textconv the owner set becomes `cat`, git's own content
TEXTCONVS = ("config", "-z", "--name-only", "--get-regexp", r"^diff\..*\.textconv$")


def own(once, args, how):
    """The command line of night-flow's own `git args` and its `how` (cwd, env) with OWN in its
    env; a diff is git's own, whatever external diff or textconv the owner set. `once` runs a
    command line with a `how`, as Outside.once does."""
    settings, command = OWN, args[:1]
    if command == ["diff"]:
        args = ["diff", "--no-ext-diff", "--no-textconv", *args[1:]]
    if command == ["range-diff"]:
        _, names, _ = once(["git", *TEXTCONVS], how)
        settings += tuple((name, "cat") for name in names.split("\0") if name)
    return ["git", *args], {**how, "env": with_settings(how.get("env") or os.environ, settings)}


def with_settings(env, settings):
    """`env` with the git `settings` ((key, value) pairs) after those it has: they win over the
    owner's and the repo's config."""
    count = env.get("GIT_CONFIG_COUNT", "")
    at = int(count) if count.isdigit() else 0
    new = {"GIT_CONFIG_COUNT": str(at + len(settings))}
    for i, (key, value) in enumerate(settings, at):
        new[f"GIT_CONFIG_KEY_{i}"], new[f"GIT_CONFIG_VALUE_{i}"] = key, value
    return {**env, **new}
