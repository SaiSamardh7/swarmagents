#!/usr/bin/env python3
"""Replay a finished or interrupted run, and say exactly what a resumed run would do (ideas 29, 95).

Reads `.swarmagents/runs/<run-id>/` and prints:

  1. An ordered timeline. If the run has `decisions.jsonl` (one JSON object per
     line: seq, ts, kind, actor, action, target, verdict) that file gives the
     order. Without it the order is: dispatch of every item that was started,
     in wave order from `workgraph.yml`, then wave manifests, worker results
     and recovery records ordered by file modification time. The output names
     the ordering source it used, because modification time is weaker evidence
     than a decision log (copying or checking out files resets it).
  2. With `--until ITEM`: the timeline stops at the first event about ITEM and
     the state of every item at that point is printed. With a decision log the
     state follows the events; without one it is only what the files can show
     (dispatched, result on file) and the output says so.
  3. The resume plan, per SKILL.md "Run State and Resume". Each item is one of:
       verified-done  done, artifact exists and its sha256 matches (or none recorded)
       invalid        marked done but the artifact is missing or the hash differs: redo
       ready          dependencies are verified-done: dispatch
       blocked        waiting on named dependencies
       stalled        active with no result on file: failed at the barrier, redo
       in-review      a result is on file (status review, or active with a result): not redone
     It lists what a resumed run would dispatch next and what it must never redo.

Findings use check-results v1 (--out DIR writes results.json and index.html):
  artifact-missing   fail  a done item's artifact is not on disk
  hash-mismatch      fail  a done item's artifact differs from its recorded sha256
  stalled-item       warn  an active item has no result
  resume-plan        pass  the dispatch list

There is no pause command. Pausing a live run needs a runtime that can stop its
workers and write the state at the barrier; this tool only reads the state a
run has already written, so it can replay and plan a resume but cannot pause.

Does NOT cover: whether a result's content is correct, tests passing (the plan
checks artifacts and hashes only), or write scopes. The `--until` state without
a decision log is an approximation. Decision-log verbs are matched by keyword
(dispatch, result, accept, reject, block), so an unusual vocabulary leaves an
item's state unchanged rather than guessing.

Usage:
  python3 tools/replay_run.py .swarmagents/runs/run-01
  python3 tools/replay_run.py .swarmagents/runs/run-01 --until WEB-04
  python3 tools/replay_run.py .swarmagents/runs/run-01 --html replay.html
"""
import argparse
import html
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402
from export_run_report import parse_items, verify  # noqa: E402

IDEA = 29
STARTED = ("active", "review", "done")
PASS_WORDS = ("pass", "approve", "accept", "ok", "done", "verified")


def read_graph(run_dir):
    text = (run_dir / "workgraph.yml").read_text(encoding="utf-8")
    meta = {}
    for field in ("run_id", "blueprint"):
        m = re.search(rf"(?m)^{field}:\s*(.+)$", text)
        meta[field] = m.group(1).strip() if m else ""
    entries = parse_items(text)
    meta["no_id"] = [n for n, item in enumerate(entries, 1) if "id" not in item]  # positions, 1-based
    items = [item for item in entries if "id" in item]
    for item in items:
        item.setdefault("status", "ready")
        item.setdefault("wave", 0)
        item.setdefault("depends_on", [])
    return meta, items


def classify(items, run_dir, project_root):
    """Return {id: {state, note, finding}} per the resume rules."""
    results = {p.stem for p in (run_dir / "results").glob("*.md")} if (run_dir / "results").is_dir() else set()
    info = {}
    for item in items:
        iid, status = item["id"], item["status"]
        if status == "done":
            symbol, note = verify(item, project_root)
            if symbol == "MISSING":
                info[iid] = {"state": "invalid", "note": note, "finding": "artifact-missing"}
            elif symbol == "MISMATCH":
                info[iid] = {"state": "invalid", "note": note, "finding": "hash-mismatch"}
            else:
                what = "sha256 match" if symbol == "verified" else (
                    "artifact exists, no hash recorded" if item.get("artifact") else "no artifact recorded to verify")
                info[iid] = {"state": "verified-done", "note": what, "finding": None}
        elif status == "review" or (status == "active" and iid in results):
            info[iid] = {"state": "in-review", "note": "a result is on file" if iid in results
                         else "status review, no result file", "finding": None}
        elif status == "active":
            info[iid] = {"state": "stalled", "note": "active but no results/%s.md" % iid, "finding": "stalled-item"}
        else:
            info[iid] = {"state": "pending", "note": "", "finding": None}
    for item in items:  # ready / blocked depend on the states above
        iid = item["id"]
        if info[iid]["state"] != "pending":
            continue
        unmet = [d for d in item["depends_on"] if info.get(d, {}).get("state") != "verified-done"]
        if unmet:
            info[iid] = {"state": "blocked", "note": "waiting on " + ", ".join(unmet), "finding": None}
        else:
            info[iid] = {"state": "ready", "note": "dependencies verified-done" if item["depends_on"]
                         else "no dependencies", "finding": None}
    return info


def resume_plan(items, info):
    redo = [i["id"] for i in items if info[i["id"]]["state"] in ("invalid", "stalled")]
    fresh = [i["id"] for i in items if info[i["id"]]["state"] == "ready"]
    never = [i["id"] for i in items if info[i["id"]]["state"] in ("verified-done", "in-review")]
    return redo + fresh, redo, never


# ---------- timeline ----------

def decision_events(path):
    events, bad = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError
        except ValueError:
            bad += 1
            continue
        events.append(obj)
    events.sort(key=lambda e: (e.get("seq") if isinstance(e.get("seq"), int) else 10**9, str(e.get("ts", ""))))
    return events, bad


def file_events(run_dir, items):
    events = [{"kind": "dispatch", "actor": "orchestrator", "action": "dispatch", "target": i["id"],
               "detail": f"wave {i['wave']}: {i.get('title', '')}"}
              for i in sorted(items, key=lambda i: i["wave"]) if i["status"] in STARTED]
    found = []
    for path in run_dir.rglob("*.md"):
        rel = path.relative_to(run_dir)
        name = path.name.lower()
        if name.startswith("wave-") and "manifest" in name:
            kind, target = "manifest", path.stem
        elif rel.parts[0] == "results":
            kind, target = "result", path.stem
        elif re.search(r"recover|^rec-", name):
            kind, target = "recovery", path.stem
        else:
            continue
        found.append((path.stat().st_mtime, {"kind": kind, "actor": "file", "action": kind, "target": target,
                                             "detail": str(rel), "ts": _stamp(path.stat().st_mtime)}))
    return events + [e for _, e in sorted(found, key=lambda t: (t[0], t[1]["detail"]))]


def _stamp(mtime):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))


def next_state(event, state):
    text = f"{event.get('kind', '')} {event.get('action', '')}".lower()
    verdict = str(event.get("verdict", "")).lower()
    if re.search(r"reject|fail|invalid", text) or verdict.startswith(("fail", "reject", "changes")):
        return "failed"
    if re.search(r"accept|verif|approve|done|complete", text) and (not verdict or verdict.startswith(PASS_WORDS)):
        return "done"
    if re.search(r"result|deliver|report", text):
        return "result-on-file"
    if re.search(r"dispatch|launch|start|assign", text):
        return "dispatched"
    if "block" in text:
        return "blocked"
    return state


def state_at(events, items):
    state = {i["id"]: "not-started" for i in items}
    for e in events:
        tgt = e.get("target")
        if tgt in state:
            state[tgt] = next_state(e, state[tgt])
    return state


def cut(events, until):
    for n, e in enumerate(events):
        if e.get("target") == until:
            return events[:n + 1]
    return events


def describe(e, n):
    when = f"{e['ts']}  " if e.get("ts") else ""
    verdict = f" -> {e['verdict']}" if e.get("verdict") else ""
    detail = f"  ({e['detail']})" if e.get("detail") else ""
    return f"{n:>3}. {when}{e.get('kind', '?'):<9} {e.get('actor', '?')}: {e.get('action', '?')} {e.get('target', '')}{verdict}{detail}"


# ---------- output ----------

def page(title, sections):
    e = html.escape
    body = "".join(f"<h2>{e(h)}</h2><pre>{e(t)}</pre>" for h, t in sections)
    return (f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{e(title)}</title>"
            f"<style>body{{font:15px/1.5 system-ui;margin:2rem auto;max-width:60rem;padding:0 1rem}}"
            f"pre{{background:#f5f5f8;padding:1rem;overflow:auto}}</style></head><body><h1>{e(title)}</h1>{body}</body></html>")


def main():
    ap = argparse.ArgumentParser(description="Replay a run and print its resume plan.")
    ap.add_argument("run_dir", type=Path, help=".swarmagents/runs/<run-id> directory")
    ap.add_argument("--until", metavar="ITEM", help="stop the timeline at the first event about ITEM and print every item's state")
    ap.add_argument("--html", type=Path, metavar="FILE", help="also write the replay as one HTML page")
    _report.base_args(ap, "replay-report")
    args = ap.parse_args()

    run_dir = args.run_dir.resolve()
    if not (run_dir / "workgraph.yml").is_file():
        _report.cannot_run(f"{args.run_dir} has no workgraph.yml")
    project_root = run_dir.parents[2] if len(run_dir.parents) >= 3 else run_dir
    meta, items = read_graph(run_dir)
    if not items:
        _report.cannot_run("workgraph.yml has no items")
    if args.until and args.until not in {i["id"] for i in items}:
        _report.cannot_run(f"--until {args.until}: no such item in the work graph")

    log = run_dir / "decisions.jsonl"
    if log.is_file():
        events, bad = decision_events(log)
        source = f"decisions.jsonl ({len(events)} events" + (f", {bad} unreadable line(s) skipped)" if bad else ")")
    else:
        events = file_events(run_dir, items)
        source = ("no decisions.jsonl; dispatch in wave order from workgraph.yml, then manifests, results and "
                  "recovery records by file modification time")
    shown = cut(events, args.until) if args.until else events

    head = f"Run {meta['run_id'] or run_dir.name}: {meta['blueprint']}\nOrdering source: {source}"
    timeline = "\n".join(describe(e, n) for n, e in enumerate(shown, 1)) or "(no events)"
    sections = [("Timeline" + (f" (stopped at {args.until})" if args.until else ""), timeline)]
    if args.until:
        st = state_at(shown, items)
        note = "" if log.is_file() else " [approximate: from files only, no decision log]"
        rows = [f"{i['id']:<8} {st[i['id']]:<15} (recorded now: {i['status']})" for i in items]
        sections.append((f"State of every item as of {args.until}{note}", "\n".join(rows)))

    info = classify(items, run_dir, project_root)
    dispatch, redo, never = resume_plan(items, info)
    plan = [f"{i['id']:<8} {info[i['id']]['state']:<14} {info[i['id']]['note']}" for i in items]
    plan += ["", "A resumed run would dispatch next: " + (", ".join(dispatch) or "nothing"),
             "  of which redo (invalid or stalled): " + (", ".join(redo) or "none"),
             "Must never redo (verified-done or in review): " + (", ".join(never) or "none")]
    sections.append(("Resume plan", "\n".join(plan)))

    print(head)
    for title, text in sections:
        print(f"\n== {title}\n{text}")
    if args.html:
        args.html.write_text(page(f"Replay of {meta['run_id'] or run_dir.name}", [("Ordering", source)] + sections),
                             encoding="utf-8")
        print(f"\nwrote {args.html}")

    print()
    rep = _report.Report("replay_run", run_dir, quiet=args.quiet)
    for pos in meta["no_id"]:
        rep.add("item-without-id", "skip", f"Work-graph entry {pos} has no id, so it is left out of the replay. "
                "Give it an id.", "workgraph.yml", f"entry {pos}", idea=IDEA)
    for item in items:
        i = info[item["id"]]
        if i["finding"] == "artifact-missing":
            rep.add("artifact-missing", "fail", f"{item['id']} is marked done but its artifact is missing: redo it",
                    item.get("artifact", ""), i["note"], idea=IDEA)
        elif i["finding"] == "hash-mismatch":
            rep.add("hash-mismatch", "fail", f"{item['id']} is marked done but its artifact changed since it was "
                    "hashed: redo it", item.get("artifact", ""), i["note"], idea=IDEA)
        elif i["finding"] == "stalled-item":
            rep.add("stalled-item", "warn", f"{item['id']} is active with no result: a resumed run treats it as "
                    "failed at the barrier and redoes it", f"results/{item['id']}.md", i["note"], idea=IDEA)
    rep.add("resume-plan", "pass", "a resumed run would dispatch: " + (", ".join(dispatch) or "nothing"),
            "workgraph.yml", "never redo: " + (", ".join(never) or "none"), idea=IDEA)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
