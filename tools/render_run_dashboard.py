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
.meta dt { font-weight: 600; } .meta dd { margin: 0 0 0.5rem; }
"""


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
