#!/usr/bin/env python3
"""Render a .swarmagents/runs/<run-id>/ directory into one self-contained,
static HTML status page: run header, task table with done-artifact hash
verification, and every other run artifact inline. Zero dependencies.

This is the free half of the roadmap's observability-dashboard item; live
worker, token, and budget views still need a real runtime.

Usage: python3 tools/render_run_dashboard.py <run-dir> [-o page.html] [--strict]
       --strict exits 1 when a done artifact is missing or fails its hash.
"""
import argparse
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_run_report import parse_items, verify  # noqa: E402

STYLE = """
body { margin: 2rem auto; max-width: 60rem; padding: 0 1rem; color: #1c1c28;
       font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
h1, h2 { line-height: 1.2; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
th, td { border: 1px solid #d5d5de; padding: 0.4rem 0.6rem; text-align: left;
         vertical-align: top; }
th { background: #f1f1f5; }
.status-done { background: #e7f5ec; }
.status-ready, .status-active { background: #fff7e0; }
.status-blocked { background: #fdeaea; }
.hash-ok { color: #19703d; font-weight: 600; }
.hash-bad { color: #b42318; font-weight: 700; }
.hash-none { color: #6b6b7b; }
pre { background: #f6f6f9; border: 1px solid #e2e2ea; border-radius: 4px;
      padding: 0.75rem; overflow-x: auto; }
.graph { max-width: 100%; height: auto; }
.node rect { fill: #f1f1f5; stroke: #6b6b7b; stroke-width: 1.5; }
.n-done rect { fill: #e7f5ec; stroke: #19703d; }
.n-ready rect, .n-active rect { fill: #fff7e0; stroke: #b26a00; }
.n-blocked rect { fill: #fdeaea; stroke: #b42318; }
.n-review rect { fill: #e8f0fd; stroke: #2457b3; }
.node text { font: 12px system-ui, sans-serif; fill: #1c1c28; }
.node .nid { font-weight: 700; }
.edge { fill: none; stroke: #6b6b7b; stroke-width: 1.4; }
.meta dt { font-weight: 600; } .meta dd { margin: 0 0 0.5rem; }
"""


NODE_W, NODE_H, COL_GAP, ROW_GAP, PAD = 200, 48, 70, 16, 12


def render_graph(items):
    """Task dependency graph as inline SVG: one column per wave, an edge per
    `depends_on`, node colour by status. Items with no wave share a last column."""
    esc = html.escape
    columns = {}
    for item in items:
        columns.setdefault(item.get("wave"), []).append(item)
    keys = sorted(k for k in columns if k is not None) + ([None] if None in columns else [])
    pos = {}
    for c, key in enumerate(keys):
        for r, item in enumerate(columns[key]):
            pos.setdefault(item.get("id"), (PAD + c * (NODE_W + COL_GAP), PAD + 20 + r * (NODE_H + ROW_GAP)))
    width = PAD * 2 + len(keys) * NODE_W + (len(keys) - 1) * COL_GAP
    height = PAD * 2 + 20 + max(len(v) for v in columns.values()) * (NODE_H + ROW_GAP)
    parts = [f'<svg class="graph" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'width="{width}" role="img" aria-label="Task dependency graph">'
             '<defs><marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" '
             'orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#6b6b7b"/></marker></defs>']
    for c, key in enumerate(keys):
        label = "no wave" if key is None else f"wave {key}"
        parts.append(f'<text x="{PAD + c * (NODE_W + COL_GAP)}" y="{PAD + 8}" font-size="12" '
                     f'font-family="system-ui, sans-serif" fill="#6b6b7b">{label}</text>')
    for item in items:
        for dep in item.get("depends_on", []):
            if dep in pos and item.get("id") in pos:
                x1, y1 = pos[dep][0] + NODE_W, pos[dep][1] + NODE_H / 2
                x2, y2 = pos[item["id"]][0], pos[item["id"]][1] + NODE_H / 2
                dx = (x2 - x1) / 2 if x2 > x1 else COL_GAP
                parts.append(f'<path class="edge" d="M{x1},{y1} C{x1 + dx},{y1} {x2 - dx},{y2} {x2},{y2}" '
                             f'marker-end="url(#arrow)"><title>{esc(item["id"])} depends on {esc(dep)}</title></path>')
    for item in items:
        x, y = pos[item.get("id")]
        status, title = item.get("status", "?"), item.get("title", "")
        short = title if len(title) <= 30 else title[:29] + "…"
        parts.append(f'<g class="node n-{esc(status)}"><title>{esc(item.get("id", "?"))}: {esc(title)} ({esc(status)})</title>'
                     f'<rect x="{x}" y="{y}" width="{NODE_W}" height="{NODE_H}" rx="6"/>'
                     f'<text class="nid" x="{x + 8}" y="{y + 19}">{esc(item.get("id", "?"))}</text>'
                     f'<text x="{x + 8}" y="{y + 37}">{esc(short)}</text></g>')
    parts.append("</svg>")
    has_links = any(i.get("depends_on") for i in items)
    note = "" if has_links else ("<p>This work graph records no dependencies, so the tasks are "
                                 "listed without edges.</p>")
    return "<h2>Task dependency graph</h2>" + note + "".join(parts)


def render(run_dir):
    run_dir = run_dir.resolve()
    project_root = run_dir.parents[2] if len(run_dir.parents) >= 3 else run_dir
    esc = html.escape
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           f"<title>swarmagents run — {esc(run_dir.name)}</title>",
           f"<style>{STYLE}</style></head><body>",
           f"<h1>Run {esc(run_dir.name)}</h1>"]
    problems = 0

    workgraph = run_dir / "workgraph.yml"
    if workgraph.is_file():
        text = workgraph.read_text(encoding="utf-8")
        out.append('<dl class="meta">')
        for field in ("run_id", "blueprint", "interrupted_after", "resume_rule"):
            m = re.search(rf"(?m)^{field}:\s*(.+)$", text)
            if m:
                out.append(f"<dt>{esc(field)}</dt><dd>{esc(m.group(1).strip())}</dd>")
        out.append("</dl>")
        items = parse_items(text)
        if items:
            counts = {}
            for item in items:
                counts[item.get("status", "?")] = counts.get(item.get("status", "?"), 0) + 1
            out.append("<p><strong>Status:</strong> "
                       + ", ".join(f"{v} {esc(k)}" for k, v in sorted(counts.items())) + "</p>")
            out.append("<table><tr><th>Task</th><th>Title</th><th>Status</th>"
                       "<th>Artifact</th><th>Hash check</th></tr>")
            for item in items:
                symbol, note = verify(item, project_root)
                problems += symbol in ("MISSING", "MISMATCH")
                klass = ("hash-ok" if symbol == "verified"
                         else "hash-none" if symbol == "—" else "hash-bad")
                status = item.get("status", "?")
                out.append(
                    f'<tr class="status-{esc(status)}"><td>{esc(item.get("id", "?"))}</td>'
                    f'<td>{esc(item.get("title", ""))}</td><td>{esc(status)}</td>'
                    f'<td>{esc(item.get("artifact", item.get("acceptance", "")))}</td>'
                    f'<td class="{klass}">{esc(symbol)} ({esc(note)})</td></tr>')
            out.append("</table>")
            out.append(render_graph(items))
    else:
        out.append("<p>No workgraph.yml in this run directory.</p>")

    for artifact in sorted(run_dir.iterdir()):
        if not artifact.is_file() or artifact.name == "workgraph.yml":
            continue
        content = artifact.read_text(encoding="utf-8", errors="replace").rstrip()
        out.append(f"<h2>{esc(artifact.name)}</h2><pre>{esc(content)}</pre>")

    if workgraph.is_file():
        out.append("<h2>Raw work graph</h2>"
                   f"<pre>{esc(workgraph.read_text(encoding='utf-8').rstrip())}</pre>")
    out.append("</body></html>")
    return "\n".join(out), problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path, help=".swarmagents/runs/<run-id> directory")
    parser.add_argument("-o", "--output", type=Path, help="write the page here instead of stdout")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when a done artifact is missing or fails its hash")
    args = parser.parse_args()
    if not args.run_dir.is_dir():
        sys.exit(f"error: {args.run_dir} is not a directory")
    page, problems = render(args.run_dir)
    if args.output:
        args.output.write_text(page, encoding="utf-8")
        print(f"wrote {args.output} ({problems} hash problem(s))")
    else:
        print(page)
    if args.strict and problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
