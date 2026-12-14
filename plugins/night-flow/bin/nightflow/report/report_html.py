"""report.html: the night (and the morning, once it adds its notes) on one self-contained page,
built by the script from the same files as report.md (#110). Inline CSS, no JavaScript, no
outside assets; links go to GitHub and to the night's raw files and images beside it."""

import html
import re
from urllib.parse import quote

from ..folder.follow_ups import follow_up_line, merged_follow_ups
from ..folder.night_files import read_night
from ..folder.night_folder import IMAGES, MORNING, MORNING_RISK, RAW, NightFolder
from ..folder.night_log import labels_of
from ..folder.tickets import night_stop_reasons
from ..folder.timeline import timeline
from ..text import elapsed, step_name
from .report import fix_state, held_line, ticket_notes
from .report_gaps import gap_lines, gaps

CSS = """
:root{--bg:#fff;--fg:#1d1f23;--mute:#6a7079;--line:#dde1e6;--card:#f6f8fa;--ok:#1a7f37;
--bad:#cf222e;--wait:#b7bec7;--run:#0969da;--fix:#8250df;--rev:#bf8700}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mute:#8d96a0;
--line:#30363d;--card:#161b22;--ok:#3fb950;--bad:#f85149;--wait:#484f58;--run:#4493f8;
--fix:#ab7df8;--rev:#d29922}}
*{box-sizing:border-box}body{margin:0 auto;max-width:960px;padding:16px;background:var(--bg);
color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif;overflow-wrap:anywhere}
a{color:var(--run)}h1{font-size:1.4em;margin:.2em 0}h2{margin-top:1.6em;border-bottom:1px solid
var(--line)}code,pre{font:13px ui-monospace,monospace}pre{white-space:pre-wrap;background:
var(--card);padding:8px;border-radius:6px}.mute{color:var(--mute)}.card{background:var(--card);
border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:10px 0}
.card h3{margin:.1em 0;font-size:1.05em}.merged{color:var(--ok)}.stopped{color:var(--bad)}
.bar{display:flex;height:12px;border-radius:6px;overflow:hidden;background:var(--line);
margin:8px 0}.bar span{display:block}.b-merged{background:var(--ok)}.b-stopped{background:
var(--bad)}.reason{white-space:pre-wrap;border-left:3px solid var(--bad);padding-left:8px}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid var(--line);
padding:3px 6px;text-align:left;vertical-align:top}.tl{position:relative;height:16px;
background:var(--card);border-radius:3px}.tl span{position:absolute;top:2px;height:12px;
min-width:2px;border-radius:2px;background:var(--run)}.tl .s-CI,.tl .s-wait{background:
var(--wait)}.tl .s-fix,.tl .s-ci-fix,.tl .s-review-fix,.tl .s-night-fix,.tl .s-rebase{background:
var(--fix)}.tl .s-review,.tl .s-ticket-review,
.tl .s-night-review{background:var(--rev)}
.row{display:grid;grid-template-columns:5.5em 1fr;gap:6px;align-items:center;margin:3px 0}
"""


def esc(text):
    return html.escape(str(text), quote=True)


def link(url, label=None):
    return f'<a href="{esc(url)}">{esc(label or url)}</a>'


INLINE = re.compile(
    r"`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\((https?://[^)\s]+)\)"
    r"|(https?://[^\s<>()]*[^\s<>().,;:])"
)


def inline(text):
    """One line of Markdown as escaped HTML: `code`, **bold**, [links](https://…) and bare URLs."""
    out, pos = [], 0
    for m in INLINE.finditer(text):
        code, bold, label, url, bare = m.groups()
        out.append(esc(text[pos : m.start()]))
        if code is not None:
            out.append(f"<code>{esc(code)}</code>")
        elif bold is not None:
            out.append(f"<strong>{esc(bold)}</strong>")
        else:
            out.append(link(url or bare, label or bare))
        pos = m.end()
    return "".join(out) + esc(text[pos:])


def md_html(text, shift=2):
    """The Markdown night-flow and its agents write (headings, lists, tables, code blocks) as
    escaped HTML, each heading `shift` levels down (an agent's `##` sits under the page's own).
    Anything else stays text."""
    out, block = [], []  # block: the open ("p" | "ul" | "ol" | "table", [lines]), if any
    lines, i = text.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith("```"):
            flush(out, block)
            code = []
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append(f"<pre>{esc(chr(10).join(code))}</pre>")
        else:
            md_line(line, shift, out, block)
    flush(out, block)
    return "\n".join(out)


def md_line(line, shift, out, block):
    """One Markdown line outside a code block: a heading goes to `out` at once; any other
    line opens or extends the `block` it belongs to."""
    heading = re.fullmatch(r"(#{1,6}) +(.*)", line)
    item = re.fullmatch(r"\s{0,3}(?:([-*])|\d+\.) +(.*)", line)
    if heading:
        flush(out, block)
        level = min(len(heading.group(1)) + shift, 6)
        out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
    elif line.lstrip().startswith("|"):
        add_line(out, block, "table", line)
    elif item:
        add_line(out, block, "ul" if item.group(1) else "ol", item.group(2))
    elif not line.strip():
        flush(out, block)
    elif block and block[0][0] in ("ul", "ol") and line.startswith(" "):
        block[0][1][-1] += " " + line.strip()  # a list item's next line
    else:
        add_line(out, block, "p", line)


def add_line(out, block, kind, line):
    """`line` into the open block if it is of `kind`, else into a new one."""
    if block and block[0][0] != kind:
        flush(out, block)
    if not block:
        block.append((kind, []))
    block[0][1].append(line)


def flush(out, block):
    """The open block, if any, as HTML into `out`; no block is open after."""
    if block:
        out.append(block_html(*block.pop()))


def block_html(kind, items):
    """A block of Markdown lines as HTML: a paragraph, a table, or a list."""
    if kind == "p":
        return "<p>" + "<br>".join(inline(x) for x in items) + "</p>"
    if kind == "table":
        rows = [r for r in items if not re.fullmatch(r"[\s|:-]+", r)]
        cells = [re.split(r"(?<!\\)\|", r.strip().strip("|")) for r in rows]
        return (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{inline(c.strip())}</td>" for c in r) + "</tr>"
                for r in cells
            )
            + "</table>"
        )
    return f"<{kind}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{kind}>"


def repo_url(t):
    """https://github.com/<owner>/<repo>, from the night's record, else from a PR link."""
    if t.night.get("repo"):
        return f"https://github.com/{t.night['repo']}"
    for v in [*t.results.values(), t.fix or {}]:
        m = re.match(r"(https://[^/]+/[^/]+/[^/]+)/pull/\d+", str(v.get("pr", "")))
        if m:
            return m.group(1)
    return None


def header(t, date, repo):
    """Repo, date, not to merge yet when the review left the owner a decision, counts, time,
    cost and a bar like the board's."""
    merged = sum(v.get("status") == "merged" for v in t.results.values())
    stopped = sum(v.get("status") == "stopped" for v in t.results.values())
    total = max(len(set(map(str, t.snap["tickets"])) | set(t.results)), 1)
    rest = total - merged - stopped if t.snap["tickets"] or t.results else 0
    took = t.log[-1].at - t.log[0].at if t.log else 0
    cost = sum(r.cost for r in t.runs)
    name = repo.split("/", 3)[-1] if repo else ""
    held = held_line(t.fix, t.night)  # first, as in report.md (#512)
    return [
        f"<h1>night-flow {esc(date)}</h1>",
        f'<p class="mute">{link(repo, name) if repo else ""}</p>',
        *([f'<p class="reason"><b>{inline(held)}</b></p>'] if held else []),
        f'<p><b class="merged">✓ {merged} merged</b> · <b class="stopped">✗ {stopped} stopped'
        f"</b> · {rest} not run · {esc(elapsed(took))} · ${cost:.2f}</p>",
        '<div class="bar">'
        f'<span class="b-merged" style="width:{100 * merged / total:.1f}%"></span>'
        f'<span class="b-stopped" style="width:{100 * stopped / total:.1f}%"></span></div>',
    ]


def piece_name(k, s):
    """A timeline Piece of ticket `k` as the page names it: its agent ("code agent"), or a wait
    ("CI wait")."""
    return f"{s.kind} wait" if s.cost is None else step_name(k, s.kind)


def card(t, k, v, steps, images=()):
    """One ticket of the night `t`: status, title, labels, links, its steps, notes, its stop
    reason in full, its ticket review, what the fix did, and its images in the night folder."""
    repo, labels = repo_url(t), labels_of(t.log)
    status = v.get("status", "not run")
    css = status.replace(" ", "-")
    mark = {"merged": "✓", "stopped": "✗"}.get(status, "…")
    links = [link(f"{repo}/issues/{k}", f"issue #{k}")] if repo else [f"#{k}"]
    if v.get("pr"):
        links.append(link(v["pr"], "PR"))
    out = [
        '<div class="card">',
        f'<h3><span class="{esc(css)}">{mark} {esc(status)}</span> #{esc(k)} '
        f"{esc(v.get('title', ''))}</h3>",
        f'<p class="mute">{" · ".join(links)}'
        + (f" · {esc(labels[k])}" if k in labels else "")
        + (f" · {esc(elapsed(t.took[k]))}" if k in t.took else "")
        + "</p>",
    ]
    if steps:
        out.append("<table><tr><th>step</th><th>time</th><th>cost</th></tr>")
        out += [
            f"<tr><td>{esc(piece_name(k, s))}</td>"
            f"<td>{esc(elapsed(s.end - s.start))}</td>"
            f"<td>{'' if s.cost is None else f'${s.cost:.2f}'}</td></tr>"
            for s in steps
        ]
        out.append("</table>")
    for note in ticket_notes(v):  # the stop reason in full, never cut (#110)
        stop = status == "stopped" and note.startswith(str(v.get("reason")))
        out.append(f'<p class="reason">{inline(note)}</p>' if stop else f"<p>{inline(note)}</p>")
    review = v.get("review")
    if review is not None:
        out.append(f"<p><b>Ticket review:</b> {len(review)} finding(s)</p>")
        out.append("<ul>" + "".join(f"<li>{inline(f)}</li>" for f in review) + "</ul>")
        if "reviewAfterFix" in v:
            still = v["reviewAfterFix"]
            out.append(
                "<p><b>After the fix:</b> "
                + (f"{len(still)} still stand(s)" if still else "every finding fixed")
                + "</p>"
            )
            if still:
                out.append("<ul>" + "".join(f"<li>{inline(f)}</li>" for f in still) + "</ul>")
    if images:
        files = (link(f"{IMAGES}/{quote(k)}/{quote(name)}", name) for name in images)
        out.append(f"<p><b>Images:</b> {' · '.join(files)}</p>")
    return [*out, "</div>"]


def timeline_rows(t, steps):
    """One bar per ticket across the night: agent runs in colour, waits grey."""
    if not t.log or not steps:
        return []
    start, end = t.log[0].at, max(t.log[-1].at, t.log[0].at + 1)
    out = ["<h2>Timeline</h2>"]
    for k in sorted(steps, key=lambda k: (k == "night", int(k) if k.isdigit() else 0)):
        spans = "".join(
            f'<span class="s-{esc(s.kind)}" title="{esc(piece_name(k, s))} '
            f'{esc(elapsed(s.end - s.start))}"'
            f' style="left:{100 * (s.start - start) / (end - start):.2f}%;'
            f'width:{100 * (s.end - s.start) / (end - start):.2f}%"></span>'
            for s in steps[k]
        )
        name = f"#{k}" if k.isdigit() else k
        state = t.results.get(k, {}).get("status", "")
        out.append(
            f'<div class="row"><span class="{esc(state)}">{esc(name)}</span>'
            f'<div class="tl">{spans}</div></div>'
        )
    out.append(
        '<p class="mute">blue: test and code agents · yellow: reviews · purple: fixes and rebase'
        " · grey: waiting (CI, a slot)</p>"
    )
    return out


def review_section(t):
    """The night review and its fix: the PR, and each finding fixed, not verified or left."""
    out = []
    if t.review is not None:
        out += ["<h2>Night review</h2>", md_html(t.review)]
    if t.fix:
        fix, merged = t.fix, t.fix["status"] == "merged"
        pr = link(fix["pr"], "the review-fix PR") if fix.get("pr") else "no PR"
        out += [
            "<h2>Review fix</h2>",
            f"<p>{esc(fix['status'])}: {pr}"
            + (f" — {inline(fix['reason'])}" if fix.get("reason") else "")
            + "</p>",
            "<table><tr><th>#</th><th>finding</th><th>state</th></tr>",
        ]
        done = [i for i in range(1, len(fix["findings"]) + 1) if str(i) not in fix["left"]]
        for i, f in enumerate(fix["findings"], 1):
            state = fix_state(i, done if merged else [], fix.get("verified"))
            why = fix["left"].get(str(i))
            out.append(
                f"<tr><td>{i}</td><td>{inline(f)}</td>"
                f"<td>{esc(state)}{f' ({inline(why)})' if why else ''}</td></tr>"
            )
        out.append("</table>")
    return out


def morning(folder, name, title):
    """A file the morning wrote, as a section: its notes go first, its risk split last."""
    text = folder.text(name)
    return [f"<h2>{title}</h2>", md_html(text)] if text is not None else []


def images(folder, k):
    """The names of ticket `k`'s images in the night folder."""
    found = folder.images_of(k)
    return sorted(p.name for p in found.iterdir()) if found.is_dir() else []


def render_html(folder_path):
    """report.html for the night in `folder_path`, as a string."""
    t, folder = read_night(folder_path), NightFolder(folder_path)
    repo, steps = repo_url(t), timeline(t.log)
    page = header(t, folder_path.name, repo)
    page += morning(folder, MORNING, "Morning")
    page.append("<h2>Tickets</h2>")
    for status in ("stopped", "merged", "running"):
        for k, v in sorted(t.results.items(), key=lambda kv: int(kv[0])):
            if v.get("status") == status:
                page += card(t, k, v, steps.get(k, []), images(folder, k))
    reasons = t.night.get("notReady", {})
    titles = t.snap.get("titles") or {}
    for n in t.snap["tickets"]:
        if str(n) not in t.results:
            why = reasons.get(str(n)) or ""
            v = {"title": titles.get(str(n), ""), "status": "not run"}
            page += card(t, str(n), v, [])[:-1]
            page += [f"<p>{esc(why)}</p>" if why else "", "</div>"]
    for s in night_stop_reasons(t.night):
        page.append(f'<p class="reason">Night stopped: {inline(s)}</p>')
    page += timeline_rows(t, steps)
    page += review_section(t)
    follow = merged_follow_ups(t.follow)
    if follow:
        page += ["<h2>Follow-ups</h2>", "<ul>"]
        page += [f"<li>{inline(follow_up_line(f))}</li>" for f in follow]
        page.append("</ul>")
    page += [md_html("\n".join(gap_lines(gaps(t))), shift=0)]
    page += morning(folder, MORNING_RISK, "Morning: risk")
    raw = [n for n in RAW if folder.has(n)]
    runs = folder.run_names()
    page += ["<h2>Raw files</h2>", "<ul>"]
    page += [f"<li>{link(n)}</li>" for n in raw] + [f"<li>{link('runs/' + n)}</li>" for n in runs]
    page += ["</ul>", '<p class="mute">Built by night-flow from the night\'s files.</p>']
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>night-flow {esc(folder_path.name)}</title><style>{CSS}</style></head><body>\n"
        + "\n".join(page)
        + "\n</body></html>\n"
    )


def write_html(folder_path):
    """Write report.html beside report.md; return its path. A night whose data files are gone
    (cleaned) keeps the page it has: None."""
    folder = NightFolder(folder_path)
    if not folder.results.exists():
        return None
    path = folder.page
    path.write_text(render_html(folder_path))
    return path
