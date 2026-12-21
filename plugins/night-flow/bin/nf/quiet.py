"""Text night-flow posts on GitHub made quiet (#484): no @-mention in it notifies anyone and no
closing keyword in it closes an issue. Code spans stay as written: GitHub reads none of them."""

import re

# what GitHub reads as an issue after a closing keyword: #3, owner/repo#3, an issue's URL, or
# a link ("[#3](url)")
ISSUE_REF = r"(?:[\w.-]+/[\w.-]+)?#\d|https?://\S+/issues/\d|\[[^\]\n]*\]\("
# a GitHub closing keyword before an issue reference ("Fixes #3", "closes: owner/repo#3")
CLOSING = re.compile(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?={ISSUE_REF})", re.I)
# an @-mention GitHub notifies: a user or an org's team, not an email's "a@b.io" nor a URL's
# "/@name"; a trailing "." or "-" is the sentence's
LOGIN = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
MENTION = re.compile(rf"(?<![\w`@/])@{LOGIN}(?:/[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?)?")
# Markdown code, a span or a fence, opened and closed by the same run of backticks
CODE_SPAN = re.compile(r"(`+).*?(?<!`)\1(?!`)", re.S)


def words(text):
    """quiet() of `text` with no code in it: each @-mention in backticks, each closing keyword
    broken by "issue" ("Fixes issue #9")."""
    said = MENTION.sub(lambda m: f"`{m.group(0)}`", text)
    return CLOSING.sub(lambda m: f"{m.group(0).rstrip()} issue ", said)


def quiet(text):
    """`text` as night-flow posts it: its @-mentions and closing keywords made harmless."""
    out, at = [], 0
    for code in CODE_SPAN.finditer(text):
        out += [words(text[at : code.start()]), code.group(0)]
        at = code.end()
    return "".join([*out, words(text[at:])])
