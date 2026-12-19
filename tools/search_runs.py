#!/usr/bin/env python3
"""Search the history of every swarmagents run under one or more directories (idea 31).

Finds each `.swarmagents/runs/<run-id>/` under the roots and searches every text
file inside it (blueprint, work graph, wave manifests, worker results,
recovery records, cost ledger, decision log, ...) for the query. Each match
prints the run, the file, the line number and the line. Matching ignores case.

Filters:
  --item ID      only runs that contain that work item, and only lines that
                 mention the id (a worker result named for it counts as a mention)
  --status S     only runs with at least one item in that status (ready, active,
                 blocked, review, done), and only lines that mention such an item
  --list         one summary line per run instead of matches: path, blueprint,
                 item counts by status, last modified. A query, if given, keeps
                 only runs that match it.

Roots default to the current directory, searched recursively; `.git`,
`node_modules`, `__pycache__` and virtual environments are skipped. Plain text
output; `--json` prints the same data as JSON. Exit 0 when something matched (or
any run was listed), 1 when nothing did, like grep.

Does NOT cover: ranking, stemming or fuzzy matching, binary files or files over
2 MB (skipped), or runs stored outside a `.swarmagents/runs/` directory. Item
status comes from `workgraph.yml`; a run without one has no item counts.

Usage:
  python3 tools/search_runs.py "hash mismatch"
  python3 tools/search_runs.py "TODO|FIXME" --regex --root ~/code/app --root ~/code/site
  python3 tools/search_runs.py --list --status blocked
  python3 tools/search_runs.py cost --item SEC-01 --json
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_run_report import parse_items  # noqa: E402

SKIP_DIRS = {".git", "node_modules", "__pycache__", "venv", ".venv", "env", ".tox"}
MAX_BYTES = 2_000_000


def find_runs(roots):
    runs = []
    for root in roots:
        for dirpath, dirnames, _ in os.walk(root):
            here = Path(dirpath)
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not (here / d / "pyvenv.cfg").exists()]
            if here.name == "runs" and here.parent.name == ".swarmagents":
                runs += sorted(p for p in here.iterdir() if p.is_dir())
                dirnames[:] = []
    return sorted(set(runs))


def read_text(path):
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def summarize(run):
    graph = run / "workgraph.yml"
    text = read_text(graph) if graph.is_file() else None
    items = parse_items(text) if text else []
    blueprint = re.search(r"(?m)^blueprint:\s*(.+)$", text or "")
    newest = max((p.stat().st_mtime for p in run.rglob("*") if p.is_file()), default=run.stat().st_mtime)
    return {"run": run.name, "path": str(run), "has_graph": bool(text),
            "blueprint": blueprint.group(1).strip() if blueprint else "",
            "items": dict(Counter(i.get("status", "?") for i in items)), "n_items": len(items),
            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(newest)),
            "ids": [(i["id"], i.get("status", "?")) for i in items if "id" in i]}


def allowed_ids(summary, item, status):
    """None means no id filter; otherwise the set of item ids a match must mention."""
    if not item and not status:
        return None
    return {i for i, s in summary["ids"] if (not item or i == item) and (not status or s == status)}


def search(run, matcher, ids):
    hits = []
    id_re = re.compile(r"\b(?:%s)\b" % "|".join(map(re.escape, sorted(ids)))) if ids else None
    for path in sorted(p for p in run.rglob("*") if p.is_file()):
        text = read_text(path)
        if text is None:
            continue
        stem_ok = ids is not None and path.parent.name == "results" and path.stem in ids
        for n, line in enumerate(text.splitlines(), 1):
            if matcher(line) and (ids is None or stem_ok or (id_re and id_re.search(line))):
                hits.append({"file": str(path.relative_to(run)), "line": n, "text": line.strip()})
    return hits


def main():
    ap = argparse.ArgumentParser(description="Search past swarmagents runs.")
    ap.add_argument("query", nargs="?", help="text to find (case-insensitive); optional with --list")
    ap.add_argument("--root", action="append", type=Path, metavar="DIR", help="directory to search (repeatable; default .)")
    ap.add_argument("--status", help="only items in this status: ready, active, blocked, review, done")
    ap.add_argument("--item", metavar="ID", help="only this work item")
    ap.add_argument("--regex", action="store_true", help="treat the query as a regular expression")
    ap.add_argument("--list", action="store_true", help="one summary line per run")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args()
    if not args.query and not args.list:
        ap.error("a query is required unless --list is given")
    roots = [r for r in (args.root or [Path(".")])]
    for r in roots:
        if not r.is_dir():
            sys.exit(f"error: {r} is not a directory")
    try:
        pattern = re.compile(args.query if args.regex else re.escape(args.query), re.I) if args.query else None
    except re.error as e:
        sys.exit(f"error: bad regular expression: {e}")
    matcher = (lambda line: bool(pattern.search(line))) if pattern else (lambda line: True)

    rows = []
    for run in find_runs(roots):
        s = summarize(run)
        ids = allowed_ids(s, args.item, args.status)
        if ids is not None and not ids:
            continue
        hits = search(run, matcher, ids) if pattern or ids is not None else []
        if pattern and not hits:
            continue
        rows.append((s, hits))

    if args.json:
        out = [{k: v for k, v in s.items() if k != "ids"} | ({} if args.list else {"matches": h}) for s, h in rows]
        print(json.dumps(out, indent=2))
    elif args.list:
        for s, _ in rows:
            counts = ", ".join(f"{v} {k}" for k, v in sorted(s["items"].items())) or "no work graph"
            print(f"{s['path']}  | {s['blueprint'] or '(no blueprint)'} | {counts} | modified {s['modified']}")
        print(f"{len(rows)} run(s)")
    else:
        total = 0
        for s, hits in rows:
            for h in hits:
                print(f"{s['path']}  {h['file']}:{h['line']}: {h['text'][:200]}")
            total += len(hits)
        print(f"{total} match(es) in {len(rows)} run(s)")
    sys.exit(0 if rows else 1)


if __name__ == "__main__":
    main()
