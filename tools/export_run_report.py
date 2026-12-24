#!/usr/bin/env python3
"""Render a .swarmagents/runs/<run-id>/ directory into one shareable markdown
report: work-graph status, done-artifact hash verification, and every other
run artifact (wave manifests, worker results, recovery records, cost ledger)
as its own section. Zero dependencies.

Usage: python3 tools/export_run_report.py <run-dir> [-o report.md] [--strict]
       --strict exits 1 when a done artifact is missing or fails its hash.
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path


def parse_items(text):
    """Parse the inline-map entries of workgraph.yml `items:`. `wave` (int),
    `depends_on` and `writes` (lists) appear only when the entry has them."""
    items = []
    for inner in re.findall(r"-\s*\{([^}]*)\}", text):
        item = {}
        for key in ("id", "status", "artifact", "sha256", "acceptance"):
            m = re.search(rf"(?:^|[,{{])\s*{key}:\s*([^,}}]+)", inner)
            if m:
                item[key] = m.group(1).strip()
        m = re.search(r"title:\s*(.+?)(?=,\s*\w+:|$)", inner)
        if m:
            item["title"] = m.group(1).strip()
        m = re.search(r"(?:^|[,{])\s*wave:\s*(\d+)", inner)
        if m:
            item["wave"] = int(m.group(1))
        for key in ("depends_on", "writes"):
            m = re.search(rf"(?:^|[,{{])\s*{key}:\s*\[([^\]]*)\]", inner)
            if m:
                item[key] = [v.strip() for v in m.group(1).split(",") if v.strip()]
        if item:
            items.append(item)
    return items


def verify(item, project_root):
    """Return (symbol, note) for an item's artifact hash."""
    artifact, want = item.get("artifact"), item.get("sha256")
    if not artifact or not want:
        return "—", "no hash recorded"
    path = project_root / artifact
    if not path.is_file():
        return "MISSING", f"{artifact} not found"
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    return ("verified", "sha256 match") if got == want else ("MISMATCH", f"{artifact} hash differs")


def render(run_dir):
    run_dir = run_dir.resolve()
    # <project>/.swarmagents/runs/<run-id> -> project root is three levels up
    project_root = run_dir.parents[2] if len(run_dir.parents) >= 3 else run_dir
    lines = [f"# Run report — {run_dir.name}", ""]
    problems = 0

    workgraph = run_dir / "workgraph.yml"
    if workgraph.is_file():
        text = workgraph.read_text(encoding="utf-8")
        for field in ("run_id", "blueprint", "interrupted_after", "resume_rule"):
            m = re.search(rf"(?m)^{field}:\s*(.+)$", text)
            if m:
                lines.append(f"- **{field}:** {m.group(1).strip()}")
        items = parse_items(text)
        if items:
            counts = {}
            for item in items:
                counts[item.get("status", "?")] = counts.get(item.get("status", "?"), 0) + 1
            lines += ["", "**Status:** " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())), "",
                      "| Task | Title | Status | Artifact | Hash check |", "|---|---|---|---|---|"]
            for item in items:
                symbol, note = verify(item, project_root)
                problems += symbol in ("MISSING", "MISMATCH")
                lines.append(f"| {item.get('id', '?')} | {item.get('title', '')} | "
                             f"{item.get('status', '?')} | {item.get('artifact', item.get('acceptance', ''))} | "
                             f"{symbol} ({note}) |")
        lines.append("")
    else:
        lines += ["No workgraph.yml in this run directory.", ""]

    for artifact in sorted(run_dir.iterdir()):
        if not artifact.is_file() or artifact.name == "workgraph.yml":
            continue
        content = artifact.read_text(encoding="utf-8", errors="replace").rstrip()
        lines.append(f"## {artifact.name}")
        lines.append("")
        if artifact.suffix in (".md", ".markdown"):
            lines += [content, ""]
        else:
            lines += ["```" + artifact.suffix.lstrip("."), content, "```", ""]

    lines += ["## Raw work graph", "", "```yaml",
              workgraph.read_text(encoding="utf-8").rstrip() if workgraph.is_file() else "(absent)",
              "```", ""]
    return "\n".join(lines), problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path, help=".swarmagents/runs/<run-id> directory")
    parser.add_argument("-o", "--output", type=Path, help="write the report here instead of stdout")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when a done artifact is missing or fails its hash")
    args = parser.parse_args()
    if not args.run_dir.is_dir():
        sys.exit(f"error: {args.run_dir} is not a directory")
    report, problems = render(args.run_dir)
    if args.output:
        args.output.write_text(report, encoding="utf-8")
        print(f"wrote {args.output} ({problems} hash problem(s))")
    else:
        print(report)
    if args.strict and problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
