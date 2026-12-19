#!/usr/bin/env python3
"""Render the committed benchmark traces into one static HTML page.

Reads every trace under evals/benchmark-runs/ (``trace/run.yml`` for the
orchestration campaigns, ``trace/result.json`` for the cross-tool campaign)
and writes a single self-contained page: inline CSS, inline SVG charts, no
JavaScript, no external fonts, scripts or images. Every number on the page is
computed from the traces at render time; where a trace lacks a field the page
says "not recorded". The prose in "What this does and does not show" is read
from the committed results documents under docs/, not written here.

The output is deterministic: sorted iteration, no generation timestamp, no
absolute paths. Links are relative and resolve from docs/benchmarks/.

NOT covered: this page does not re-run any grader (tests/test_proof.py does),
and orchestrator tokens were never metered, so they cannot appear here.

PUBLISHING: this tool only generates and commits a file. Publishing the page
anywhere (GitHub Pages or otherwise) is an external action that needs the
user's explicit approval; nothing here enables or configures any publishing.

Usage:
    python3 tools/render_benchmark_page.py                  # write docs/benchmarks/index.html
    python3 tools/render_benchmark_page.py --check          # exit 1 if the committed page is stale
    python3 tools/render_benchmark_page.py --runs DIR -o OUT.html
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNS = ROOT / "evals" / "benchmark-runs"
DEFAULT_OUT = ROOT / "docs" / "benchmarks" / "index.html"
LINK_RUNS = "../../evals/benchmark-runs"   # runs dir as seen from docs/benchmarks/
LINK_DOCS = ".."                            # docs dir as seen from docs/benchmarks/
NR = "not recorded"
RESULT_DOCS = [  # (file, short title)
    ("benchmark-results-2026-11-27-slice.md", "Full 10-task suite, 2026-11-27"),
    ("benchmark-results-2026-12-11-n3.md", "Three campaigns, n=3, 2026-12-11"),
    ("benchmark-results-2026-12-11-crosstool.md", "Cross-tool campaign, 2026-12-11"),
]
PALETTE = ["#1f5fa8", "#a34700", "#2e7d32", "#6a1b9a"]  # all >= 5:1 on white


# ---------------------------------------------------------------- parsing

def _top_level(text):
    """Map each top-level key of a run.yml to (inline value, indented lines)."""
    out, key = {}, None
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if m:
            key = m.group(1)
            out[key] = (m.group(2), [])
        elif key and line.startswith((" ", "\t")):
            out[key][1].append(line)
    return out


def _strip_comment(s):
    return re.sub(r"\s+#.*$", "", s).strip()


def _int(s):
    m = re.match(r"\s*(\d+)", s or "")
    return int(m.group(1)) if m else None


def parse_run_yml(text):
    top = _top_level(text)
    rec = {"arm": _strip_comment(top["arm"][0]) if "arm" in top else None,
           "task_name": _strip_comment(top["task"][0]) if "task" in top else None,
           "launches": _int(top["worker_launches"][0]) if "worker_launches" in top else None,
           "recoveries": _int(top["recovery_rounds"][0]) if "recovery_rounds" in top else None}
    tokens, unmetered = None, False
    if "tokens_total_measured" in top:
        tokens = _int(top["tokens_total_measured"][0])
    else:
        found = re.findall(r"\btokens_total:\s*(\d+)", text)
        if found:
            tokens = sum(int(x) for x in found)
        elif rec["launches"] == 0:
            tokens = 0  # direct mode: no worker was launched, so no worker tokens
            unmetered = bool(re.search(r"tokens:\s*not-reported", text))  # shown as "not recorded"
    rec["tokens"] = tokens
    rec["unmetered"] = unmetered
    rec["gates"] = _gates(top.get("gates"))
    rec["defects"] = _defects(top.get("defects_found_after_completion"))
    return rec


def _gates(entry):
    if entry is None:
        return None
    inline, block = entry
    inline = _strip_comment(inline)
    if inline.startswith("{") and inline.endswith("}"):
        return inline[1:-1].strip() or None
    if inline:
        return inline
    parts = [_strip_comment(b).strip() for b in block if b.strip()]
    return ", ".join(p for p in parts if p) or None


def _defects(entry):
    if entry is None:
        return None
    inline, block = entry
    inline = _strip_comment(inline)
    if inline == "[]":
        return 0
    if _int(inline) is not None:
        return _int(inline)
    items = [b for b in block if re.match(r"\s+-\s", b)]
    return len(items) if items else None


def _task_key(name):
    m = re.match(r"t(\d+)$", name)
    return (0, int(m.group(1))) if m else (1, name)


def load_runs(runs_dir):
    """Return {campaign: {arm: {task: record}}} for every committed trace."""
    data = {}
    for cdir in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        for adir in sorted(p for p in cdir.iterdir() if p.is_dir()):
            for tdir in sorted((p for p in adir.iterdir() if p.is_dir()),
                               key=lambda p: _task_key(p.name)):
                trace = tdir / "trace"
                rel = f"{cdir.name}/{adir.name}/{tdir.name}/trace/"
                if (trace / "run.yml").is_file():
                    rec = parse_run_yml((trace / "run.yml").read_text(encoding="utf-8"))
                    rec.update(kind="run", link=rel + "run.yml")
                elif (trace / "result.json").is_file():
                    j = json.loads((trace / "result.json").read_text(encoding="utf-8"))
                    rec = {"kind": "session", "link": rel + "result.json",
                           "arm": j.get("arm"), "score": j.get("score"),
                           "cost": j.get("cost_usd"), "wall": j.get("wall_s"),
                           "turns": j.get("turns"), "out_tok": j.get("out_tok"),
                           "in_tok": j.get("in_tok"), "cache_read": j.get("cache_read"),
                           "cache_create": j.get("cache_create")}
                    parts = [rec["in_tok"], rec["out_tok"], rec["cache_read"], rec["cache_create"]]
                    rec["tokens"] = None if None in parts else sum(parts)
                else:
                    continue
                data.setdefault(cdir.name, {}).setdefault(adir.name, {})[tdir.name] = rec
    return data


# ---------------------------------------------------------------- helpers

def n(v, fmt="{:,}"):
    return NR if v is None else fmt.format(v)


def esc(s):
    return html.escape(str(s), quote=True)


def shown(r):
    """A run's token figure for display: None (not recorded) when the trace reports none."""
    return None if r.get("unmetered") else r["tokens"]


def total(values):
    """Sum of known values; None when no value is known."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def campaign_date(name):
    m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
    return m.group(1) if m else None


def inline_md(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"~~(.+?)~~", r"<s>\1</s>", s)
    return re.sub(r"(?<![\w*])\*([^*]+)\*(?!\w)", r"<em>\1</em>", s)


def doc_section(path, heading_prefix):
    """List items of the first '## <prefix>...' section of a markdown file."""
    if not path.is_file():
        return None
    items, inside = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].startswith(heading_prefix)
            continue
        if not inside:
            continue
        m = re.match(r"^(?:\d+\.|-)\s+(.*)$", line)
        if m:
            items.append(m.group(1))
        elif items and line.startswith("   ") and line.strip():
            items[-1] += " " + line.strip()
    return items or None


# ---------------------------------------------------------------- charts

def nice_ticks(vmax):
    if vmax <= 0:
        return [0, 1]
    raw = vmax / 5
    mag = 10 ** (len(str(int(raw))) - 1) if raw >= 1 else 1
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    ticks, t = [], 0
    while t < vmax + step:
        ticks.append(t)
        t += step
    return ticks


def bar_chart(cid, title, desc, groups, series, axis_title, group_title, fmt):
    """Horizontal grouped bars. groups = [(label, [value or None per series])]."""
    left, right, bh, gap, ggap, top = 150, 150, 16, 3, 14, 26
    width = 780
    vmax = max([v for _, vs in groups for v in vs if v is not None] or [0])
    ticks = nice_ticks(vmax)
    scale = (width - left - right) / ticks[-1]
    gh = len(series) * bh + (len(series) - 1) * gap
    height = top + len(groups) * (gh + ggap) + 44
    o = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="{cid}-t {cid}-d" '
         f'class="chart">',
         f'<title id="{cid}-t">{esc(title)}</title><desc id="{cid}-d">{esc(desc)}</desc>',
         f'<text x="{left - 8}" y="14" class="axis" text-anchor="end">{esc(group_title)}</text>']
    base = height - 36
    for t in ticks:
        x = left + t * scale
        o.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{base}" class="grid"/>')
        o.append(f'<text x="{x:.1f}" y="{base + 14}" class="tick" text-anchor="middle">{fmt(t)}</text>')
    o.append(f'<text x="{left + (width - left - right) / 2:.1f}" y="{base + 30}" '
             f'class="axis" text-anchor="middle">{esc(axis_title)}</text>')
    o.append(f'<line x1="{left}" y1="{top - 6}" x2="{left}" y2="{base}" class="axisline"/>')
    y = top
    for label, values in groups:
        o.append(f'<text x="{left - 8}" y="{y + gh / 2 + 4:.1f}" class="cat" text-anchor="end">{esc(label)}</text>')
        for i, v in enumerate(values):
            by = y + i * (bh + gap)
            if v is None:
                o.append(f'<text x="{left + 6}" y="{by + 12}" class="val">{esc(series[i][0])}: {NR}</text>')
                continue
            w = max(v * scale, 1.0)
            o.append(f'<rect x="{left}" y="{by}" width="{w:.1f}" height="{bh}" fill="{series[i][1]}"/>')
            o.append(f'<text x="{left + w + 5:.1f}" y="{by + 12}" class="val">{esc(series[i][0])} {fmt(v)}</text>')
        y += gh + ggap
    o.append("</svg>")
    legend = ""
    if len(series) > 1:
        legend = '<p class="legend">' + " ".join(
            f'<span><i style="background:{c}"></i>{esc(nm)}</span>' for nm, c in series) + "</p>"
    return f'<figure>{legend}{"".join(o)}</figure>'


def fmt_int(v):
    return f"{int(v):,}"


# ---------------------------------------------------------------- tables

def table(headers, rows, caption, num_cols=()):
    h = "".join(f'<th scope="col"{" class=num" if i in num_cols else ""}>{esc(c)}</th>'
                for i, c in enumerate(headers))
    body = []
    for row in rows:
        cells = []
        for i, c in enumerate(row):
            raw = isinstance(c, tuple)
            text = c[0] if raw else esc(c)
            cls = ' class="num"' if i in num_cols else ""
            if not raw and c == NR:
                cls = ' class="nr num"' if i in num_cols else ' class="nr"'
            cells.append(f"<td{cls}>{text}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class="tw"><table><caption>{esc(caption)}</caption><thead><tr>{h}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def trace_link(rec):
    return (f'<a href="{LINK_RUNS}/{esc(rec["link"])}">trace</a>',)


def task_label(task, fixtures):
    slug = next(iter(sorted(fixtures.glob(f"{task}-*"))), None) if fixtures else None
    return f"{task} {slug.name[len(task) + 1:]}" if slug else task


# ---------------------------------------------------------------- sections

def campaign_sections(data, fixtures):
    out = []
    run_campaigns = [c for c in data if any(r["kind"] == "run" for a in data[c].values() for r in a.values())]
    sess_campaigns = [c for c in data if c not in run_campaigns]
    tok_totals = {c: {a: total(r["tokens"] for r in data[c][a].values()) for a in sorted(data[c])}
                  for c in run_campaigns}
    arms_all = sorted({a for c in run_campaigns for a in data[c]})
    series = [(a, PALETTE[i % len(PALETTE)]) for i, a in enumerate(arms_all)]

    # chart 1: total tokens per arm per campaign
    groups = [(c, [tok_totals[c].get(a) for a in arms_all]) for c in run_campaigns]
    rows = [[c] + [n(tok_totals[c].get(a)) for a in arms_all] + [reduction(tok_totals[c])] for c in run_campaigns]
    out.append('<section id="totals"><h2>Total worker tokens per arm, per campaign</h2>'
               "<p>Each bar is the sum of measured worker tokens over all ten tasks of one arm in one campaign. "
               "Shorter is cheaper.</p>"
               + bar_chart("c-totals", "Total worker tokens per arm per campaign",
                           "Horizontal bars, one per arm, grouped by campaign; values are printed on each bar.",
                           groups, series, "Worker tokens (measured, all ten tasks)", "Campaign", fmt_int)
               + table(["Campaign"] + [f"{a} tokens" for a in arms_all] + ["Adaptive vs full"], rows,
                       "Same numbers as the chart", num_cols=range(1, len(arms_all) + 2))
               + "</section>")

    for c in run_campaigns:
        arms = sorted(data[c])
        tasks = sorted({t for a in arms for t in data[c][a]}, key=_task_key)
        sec = [f'<section id="{esc(c)}"><h2>Campaign {esc(c)}</h2>']
        sec.append(bar_chart(f"c-{c}", f"Tokens per task by arm, campaign {c}",
                             "Horizontal bars, one per arm for each task; values printed on each bar.",
                             [(task_label(t, fixtures), [shown(data[c][a][t]) if t in data[c][a] else None for a in arms])
                              for t in tasks],
                             [(a, dict(series)[a]) for a in arms], "Worker tokens (measured)", "Task", fmt_int))
        rows, srows = [], []
        for t in tasks:
            for a in arms:
                r = data[c][a].get(t)
                if r is None:
                    continue
                rows.append([task_label(t, fixtures), a, n(r["launches"]), n(shown(r)),
                             r["gates"] or NR, n(r["recoveries"]), n(r["defects"]), trace_link(r)])
        for a in arms:
            rs = list(data[c][a].values())
            srows.append([a, n(total(r["launches"] for r in rs)), n(total(r["tokens"] for r in rs)),
                          n(total(r["recoveries"] for r in rs)), n(total(r["defects"] for r in rs))])
        sec.append(table(["Arm", "Worker launches", "Tokens (measured)", "Recovery rounds",
                          "Defects after completion"], srows, f"Campaign {c}: totals per arm",
                         num_cols=range(1, 5)))
        sec.append(table(["Task", "Arm", "Worker launches", "Tokens (measured)", "Gate outcomes",
                          "Recovery rounds", "Defects after completion", "Raw"], rows,
                         f"Campaign {c}: task by arm", num_cols=(2, 3, 5, 6)))
        sec.append("</section>")
        out.append("".join(sec))

    for c in sess_campaigns:
        arms = sorted(data[c])
        tasks = sorted({t for a in arms for t in data[c][a]}, key=_task_key)
        series_c = [(a, PALETTE[i % len(PALETTE)]) for i, a in enumerate(arms)]
        costs = {a: total(r["cost"] for r in data[c][a].values()) for a in arms}
        groups = [(a, [costs[a]]) for a in arms]
        money = lambda v: f"${v:,.3f}"  # noqa: E731
        sec = [f'<section id="{esc(c)}"><h2>Campaign {esc(c)} (cross-tool, one headless session per cell)</h2>',
               "<p>These traces are session usage reports, not orchestration traces, so launches, gates, "
               "recovery rounds and defects were not recorded.</p>",
               bar_chart(f"c-{c}", f"Total session cost per arm, campaign {c}",
                         "One horizontal bar per tool arm; dollar values printed on each bar.",
                         groups, [("cost", PALETTE[0])], "Session cost, USD (all ten tasks)", "Arm", money)]
        base = costs.get("bare")
        srows = []
        for a in arms:
            rs = list(data[c][a].values())
            delta = NR if not base or costs[a] is None else f"{(costs[a] / base - 1) * 100:+.1f}%"
            srows.append([a, money(costs[a]) if costs[a] is not None else NR,
                          delta if a != "bare" else "baseline",
                          n(total(r["wall"] for r in rs), "{:,.1f} s"), n(total(r["tokens"] for r in rs))])
        sec.append(table(["Arm", "Total cost", "vs bare", "Total wall clock", "Tokens (input+output+cache)"],
                         srows, f"Campaign {c}: totals per arm", num_cols=range(1, 5)))
        rows = []
        for t in tasks:
            for a in arms:
                r = data[c][a].get(t)
                if r is None:
                    continue
                rows.append([task_label(t, fixtures), a, r["score"] or NR, NR,
                             n(r["tokens"]), n(r["out_tok"]), NR, NR, NR,
                             n(r["cost"], "${:,.3f}"), n(r["wall"], "{:,.1f} s"), trace_link(r)])
        sec.append(table(["Task", "Arm", "Grader score", "Worker launches", "Tokens (input+output+cache)",
                          "of which output", "Gate outcomes", "Recovery rounds", "Defects after completion",
                          "Cost", "Wall clock", "Raw"], rows, f"Campaign {c}: task by arm",
                         num_cols=(4, 5, 9, 10)))
        sec.append("</section>")
        out.append("".join(sec))
    return out


def reduction(by_arm):
    a, f = by_arm.get("adaptive"), by_arm.get("full")
    if not a or not f:
        return NR
    return f"{(1 - a / f) * 100:.1f}% fewer tokens"


def header_section(data, runs_dir_is_default):
    rc = [c for c in data if any(r["kind"] == "run" for a in data[c].values() for r in a.values())]
    n_runs = sum(len(ts) for c in data for ts in data[c].values())
    n_run_yml = sum(1 for c in rc for ts in data[c].values() for r in ts.values())
    tasks = {t for c in data for ts in data[c].values() for t in ts}
    dates = sorted(d for d in map(campaign_date, data) if d)
    grand = total(r["tokens"] for c in rc for ts in data[c].values() for r in ts.values())
    sess = total(r["tokens"] for c in data if c not in rc for ts in data[c].values() for r in ts.values())
    span = NR if not dates else (dates[0] if dates[0] == dates[-1] else f"{dates[0]} to {dates[-1]}")
    return (
        "<header><h1>swarmagents benchmark results</h1>"
        "<p class=\"lede\">swarmagents is a skill that coordinates several AI coding agents on one job. "
        "These benchmarks ask a plain question: does it get the same work done for less, and what does its "
        "process cost on small tasks? The same ten small programming tasks were run under different set-ups, "
        "and every run left a trace file that is committed to the repository. Everything below is computed "
        "from those files when this page is generated.</p>"
        f"<ul class=\"facts\"><li><strong>{len(data)}</strong> campaigns, run on <strong>{esc(span)}</strong></li>"
        f"<li><strong>{len(tasks)}</strong> distinct tasks</li>"
        f"<li><strong>{n_runs}</strong> task-runs in total ({n_run_yml} orchestration traces, "
        f"{n_runs - n_run_yml} cross-tool sessions)</li>"
        f"<li>Grand total of measured worker tokens in the orchestration traces: "
        f"<strong data-grand-total=\"{grand if grand is not None else ''}\">{n(grand)}</strong></li>"
        f"<li>Cross-tool sessions, all token kinds including cache reads (reported separately because it "
        f"is a different measure): <strong>{n(sess)}</strong></li></ul>"
        "<p><a href=\"#totals\">Totals</a> &middot; "
        + " &middot; ".join(f'<a href="#{esc(c)}">{esc(c)}</a>' for c in sorted(data))
        + " &middot; <a href=\"#limits\">What this does and does not show</a> &middot; "
        "<a href=\"#sources\">Sources</a></p></header>")


def limits_section(data):
    facts = []
    for c in sorted(data):
        by_arm = {a: total(r["tokens"] for r in ts.values()) for a, ts in data[c].items()
                  if all(r["kind"] == "run" for r in ts.values())}
        if by_arm.get("adaptive") and by_arm.get("full"):
            rec = {a: total(r["recoveries"] for r in data[c][a].values()) for a in ("adaptive", "full")}
            facts.append(f"{c}: adaptive used {by_arm['adaptive']:,} tokens, full used {by_arm['full']:,} "
                         f"({reduction(by_arm)}); recovery rounds {n(rec['adaptive'])} vs {n(rec['full'])}.")
    for c in sorted(data):
        costs = {a: total(r.get("cost") for r in ts.values()) for a, ts in data[c].items()
                 if all(r["kind"] == "session" for r in ts.values())}
        if costs.get("bare"):
            for a in sorted(costs):
                if a != "bare" and costs[a] is not None:
                    facts.append(f"{c}: {a} cost ${costs[a]:,.3f} against ${costs['bare']:,.3f} for bare, "
                                 f"{(costs[a] / costs['bare'] - 1) * 100:+.1f}%.")
    cells = sum(len(ts) for c in data for ts in data[c].values())
    facts.append(f"Every campaign, arm and task combination was run once ({cells} runs in all), "
                 "so no single cell has a variance estimate.")
    missing = sum(1 for c in data for ts in data[c].values() for r in ts.values() if shown(r) is None)
    facts.append(f"Runs with no token figure recorded: {missing}. "
                 "Token totals on this page do not include those runs.")
    out = ['<section id="limits"><h2>What this does and does not show</h2>',
           "<p>The first list is computed from the traces. The lists after it are quoted from the committed "
           "results documents, including the unfavourable findings, and are not edited here.</p>",
           "<h3>Computed from the traces</h3><ul>" + "".join(f"<li>{esc(f)}</li>" for f in facts) + "</ul>"]
    for fname, title in RESULT_DOCS:
        path = ROOT / "docs" / fname
        for prefix, label in (("What this actually shows", "What it shows"), ("Limitations", "Limitations")):
            items = doc_section(path, prefix)
            if items:
                out.append(f'<h3>{esc(title)}: {label}</h3><ul>'
                           + "".join(f"<li>{inline_md(i)}</li>" for i in items) + "</ul>")
    out.append("</section>")
    return "".join(out)


def sources_section(data):
    docs = [(f, t) for f, t in RESULT_DOCS if (ROOT / "docs" / f).is_file()]
    plan = [("benchmark-plan.md", "Benchmark plan (preregistered tasks, metrics and targets)")]
    links = "".join(f'<li><a href="{LINK_DOCS}/{f}">{esc(t)}</a></li>' for f, t in plan + docs
                    if (ROOT / "docs" / f).is_file())
    runs = "".join(f'<li><a href="{LINK_RUNS}/{esc(c)}/">{esc(c)}</a>: raw run outputs and traces</li>'
                   for c in sorted(data))
    return (f'<section id="sources"><h2>Sources</h2><h3>Results documents</h3><ul>{links}</ul>'
            f"<h3>Raw traces</h3><ul>{runs}</ul>"
            "<p>The trace file for each row is linked from the \"Raw\" column of the tables. "
            "The repository's tests re-run every grader and re-sum these traces on every push.</p></section>")


CSS = """
:root{color-scheme:light}
body{font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#1a1a1a;
background:#fff;margin:0 auto;max-width:62rem;padding:1.5rem 1rem 4rem}
h1{font-size:2rem;margin:.2em 0}h2{margin-top:2.4em;border-bottom:2px solid #ddd;padding-bottom:.2em}
h3{margin-top:1.6em}a{color:#0b4f9c}code{background:#f0f0f0;padding:0 .25em;border-radius:3px}
.lede{font-size:1.1rem;max-width:46rem}.facts li{margin:.2em 0}
.tw{overflow-x:auto;margin:1em 0}table{border-collapse:collapse;font-size:.88rem;width:100%}
caption{text-align:left;font-weight:600;padding:.3em 0}
th,td{border:1px solid #ccc;padding:.3em .55em;text-align:left;vertical-align:top}
th{background:#eee}.num{text-align:right;font-variant-numeric:tabular-nums}.nr{color:#555;font-style:italic}
figure{margin:1em 0}.chart{width:100%;height:auto;max-width:780px}
.chart .grid{stroke:#ddd;stroke-width:1}.chart .axisline{stroke:#333}
.chart text{fill:#1a1a1a;font:12px system-ui,sans-serif}.chart .tick{fill:#444;font-size:11px}
.chart .axis{font-weight:600}.chart .val{font-size:11px}
.legend span{margin-right:1.2em}.legend i{display:inline-block;width:.9em;height:.9em;margin-right:.35em;
vertical-align:-.1em}
"""


def render(runs_dir):
    data = load_runs(runs_dir)
    fixtures = runs_dir.parent / "benchmark-fixtures"
    body = [header_section(data, True)]
    body += campaign_sections(data, fixtures if fixtures.is_dir() else None)
    body.append(limits_section(data))
    body.append(sources_section(data))
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>swarmagents benchmark results</title>"
            f"<style>{CSS}</style></head><body>\n" + "\n".join(body) + "\n</body></html>\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render the benchmark traces into a static HTML page.")
    ap.add_argument("--runs", type=Path, default=DEFAULT_RUNS, help="benchmark-runs directory")
    ap.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT, help="output HTML file")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if the committed page differs from a fresh render")
    args = ap.parse_args(argv)
    if not args.runs.is_dir():
        print(f"error: runs directory not found: {args.runs}", file=sys.stderr)
        return 2
    page = render(args.runs)
    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.is_file() else None
        if current != page:
            print(f"STALE: {args.out} does not match the committed traces. "
                  "Regenerate it with: python3 tools/render_benchmark_page.py", file=sys.stderr)
            return 1
        print(f"ok: {args.out} matches the committed traces")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(page.encode("utf-8"))  # bytes: same output on every platform, and Python 3.9 has no newline= here
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
