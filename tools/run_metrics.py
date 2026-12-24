#!/usr/bin/env python3
"""Aggregate the benchmark traces (`**/trace/run.yml`) into honest metrics (ideas 81, 82, 83).

Reports only what the traces record. Anything they do not record prints
"not recorded": never zero, never a guess. In particular `tokens_total_measured: 0`
on a run with no measured agent is read as "not reported" (the trace says the
orchestrator's own work is not metered), and an agent with `tokens: not-reported`
has no token count.

Sections:
  Overall (per campaign and arm)  runs, worker launches, tokens, gates passed.
  Model choices by task (83)      per task and model: agents, median and total
                                  tokens, and what happened at the gates in the
                                  runs the model took part in.
  Do repairs introduce new failures (81)
                                  `defects_found_after_completion` for runs with
                                  at least one recovery round versus runs with
                                  none, and each run that had both.
  Which checks catch defects (82) a stage-level tally: caught at a gate versus
                                  found after completion.

Limits you should keep in mind when reading the numbers:
  * Samples are small (a few dozen runs, one task each per arm and campaign).
    The repair comparison (81) shows association, not cause.
  * Model choice is confounded with campaign, arm and task: each campaign used
    one model family, so the model table describes cost and outcomes per model,
    not which model is better.
  * The traces have no per-defect field naming the check that caught it. Report
    (82) is therefore stage-level only, plus free-text recovery evidence which
    is labelled as such.
  * A "gates passed" figure counts only runs whose `gates` field is structured
    (a map of stage to verdict). Direct-mode runs record prose, which is not
    counted as pass or fail.

Usage:
  python3 tools/run_metrics.py                    # default: evals/benchmark-runs, text
  python3 tools/run_metrics.py evals/benchmark-runs --markdown
  python3 tools/run_metrics.py some/traces --json
"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

NR = "not recorded"


# ---------- reading run.yml (the small YAML subset the traces use) ----------

def strip_comment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'" and (i == 0 or line[i - 1] in " :[{,-"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def scalar(value):
    v = value.strip()
    if v == "":
        return None
    if v[0] in "\"'" and v[-1] == v[0] and len(v) > 1:
        return v[1:-1]
    if v.startswith("{") and v.endswith("}"):
        return flow_map(v[1:-1])
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        return [scalar(p) for p in inner.split(",")] if inner else []
    return int(v) if re.fullmatch(r"-?\d+", v) else v


def flow_map(inner):
    quoted = [m.span() for m in re.finditer(r"\"[^\"]*\"|'[^']*'", inner)]
    marks = [m for m in re.finditer(r"(?:^|,)\s*([A-Za-z_][\w-]*):(?=\s|$)", inner)
             if not any(a <= m.start(1) < b for a, b in quoted)]
    out = {}
    for n, m in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(inner)
        out[m.group(1)] = scalar(inner[m.end():end].rstrip().rstrip(","))
    return out


def parse_block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return parse_list(lines, i, indent)
    return parse_map(lines, i, indent)


def parse_map(lines, i, indent):
    out = {}
    while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("-"):
        m = re.match(r"([A-Za-z_][\w -]*?):(?:\s+(.*))?$", lines[i][1])
        if not m:
            i += 1
            continue
        key, rest = m.group(1), m.group(2)
        i += 1
        if rest:
            out[key] = scalar(rest)
        elif i < len(lines) and lines[i][0] > indent:
            out[key], i = parse_block(lines, i, lines[i][0])
        else:
            out[key] = None
    return out, i


def parse_list(lines, i, indent):
    out = []
    while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("-"):
        rest = lines[i][1][1:].strip()
        if re.match(r"[A-Za-z_][\w -]*?:(\s|$)", rest) and not rest.startswith(("{", "[")):
            lines[i] = (indent + 2, rest)  # a block map whose first key sits on the dash line
            item, i = parse_map(lines, i, indent + 2)
            out.append(item)
        else:
            out.append(scalar(rest))
            i += 1
    return out, i


def parse_run_yml(text):
    lines = []
    for raw in text.splitlines():
        s = strip_comment(raw)
        if s.strip():
            lines.append((len(s) - len(s.lstrip()), s.strip()))
    return parse_map(lines, 0, lines[0][0])[0] if lines else {}


# ---------- normalising one run ----------

def as_int(v):
    if isinstance(v, int):
        return v
    m = re.match(r"\d+", v) if isinstance(v, str) else None
    return int(m.group()) if m else None


def defect_count(v):
    return len(v) if isinstance(v, list) else as_int(v)


def gate_map(gates):
    """{stage: final verdict text} for a structured gates map, else None."""
    if isinstance(gates, dict) and gates:
        return {k: str(v) for k, v in gates.items()}
    return None


def gate_outcome(gates):
    g = gate_map(gates)
    if g is None:
        return "no structured gate record"
    final = [v.split("->")[-1].strip().lower() for v in g.values()]
    repaired = any("->" in v or "changes-required" in v for v in g.values())
    if all(f.startswith(("pass", "approve", "accepted")) for f in final):
        return "passed after repair" if repaired else "passed"
    return "not passed"


def load_run(path, root):
    data = parse_run_yml(path.read_text(encoding="utf-8"))
    rel = path.relative_to(root).parts
    parts = rel[:-2]  # campaign / arm / task when the tree has the usual shape
    campaign = parts[0] if len(parts) >= 3 else str(data.get("campaign") or NR)
    arm = parts[1] if len(parts) >= 3 else str(data.get("arm") or NR)
    task_name = str(data.get("task") or (parts[2] if len(parts) >= 3 else NR))
    m = re.match(r"t\d+", task_name)
    agents = []
    for a in data.get("agents") or []:
        if not isinstance(a, dict):
            continue
        model = str(a.get("model") or NR).split()[0]
        tokens = a.get("tokens_total") if isinstance(a.get("tokens_total"), int) else None
        agents.append({"agent": str(a.get("agent", "?")), "model": model, "tokens": tokens})
    agent_tokens = [a["tokens"] for a in agents if a["tokens"] is not None]
    measured = data.get("tokens_total_measured")
    tokens = measured if isinstance(measured, int) and measured > 0 else (sum(agent_tokens) or None)
    recoveries = [r for r in (data.get("recoveries") or []) if isinstance(r, dict)]
    return {"file": "/".join(rel), "campaign": campaign, "arm": arm.split()[0], "task_id": m.group() if m else task_name,
            "task": task_name, "launches": as_int(data.get("worker_launches")), "agents": agents, "tokens": tokens,
            "recovery_rounds": as_int(data.get("recovery_rounds")), "recoveries": recoveries,
            "gates": data.get("gates"), "gate_outcome": gate_outcome(data.get("gates")),
            "defects": defect_count(data.get("defects_found_after_completion")),
            "defect_items": [d for d in (data.get("defects_found_after_completion") or []) if isinstance(d, dict)]
            if isinstance(data.get("defects_found_after_completion"), list) else [],
            "verification": str(data.get("verification") or "")}


# ---------- aggregation ----------

def fmt(n):
    return NR if n is None else f"{n:,}"


def overall(runs):
    groups = defaultdict(list)
    for r in runs:
        groups[(r["campaign"], r["arm"])].append(r)
    rows = []
    for (campaign, arm), rs in sorted(groups.items()):
        launches = [r["launches"] for r in rs if r["launches"] is not None]
        toks = [r["tokens"] for r in rs if r["tokens"] is not None]
        structured = [r for r in rs if r["gate_outcome"] != "no structured gate record"]
        passed = sum(r["gate_outcome"].startswith("passed") for r in structured)
        rows.append({"campaign": campaign, "arm": arm, "runs": len(rs),
                     "launches": sum(launches) if launches else None,
                     "tokens": sum(toks) if toks else None, "tokens_runs": len(toks),
                     "gates_passed": passed, "gates_recorded": len(structured)})
    return rows


def models_by_task(runs):
    labels = defaultdict(Counter)
    cells = defaultdict(lambda: {"agents": 0, "tokens": [], "runs": []})
    for r in runs:
        labels[r["task_id"]][r["task"]] += 1
        for model in {a["model"] for a in r["agents"]}:
            cell = cells[(r["task_id"], model)]
            cell["runs"].append(r)
            for a in r["agents"]:
                if a["model"] == model:
                    cell["agents"] += 1
                    if a["tokens"] is not None:
                        cell["tokens"].append(a["tokens"])
    rows = []
    for (tid, model), c in sorted(cells.items(), key=lambda kv: (int(re.sub(r"\D", "", kv[0][0]) or 0), kv[0][1])):
        name = labels[tid].most_common(1)[0][0]
        rows.append({"task": name if name.startswith(tid) else tid, "model": model, "agents": c["agents"],
                     "agents_with_tokens": len(c["tokens"]),
                     "median_tokens": int(statistics.median(c["tokens"])) if c["tokens"] else None,
                     "total_tokens": sum(c["tokens"]) if c["tokens"] else None, "runs": len(c["runs"]),
                     "gate_outcomes": dict(Counter(r["gate_outcome"] for r in c["runs"]))})
    return rows


def repairs(runs):
    known = [r for r in runs if r["recovery_rounds"] is not None and r["defects"] is not None]
    groups = {"with a repair": [r for r in known if r["recovery_rounds"] > 0],
              "no repair": [r for r in known if r["recovery_rounds"] == 0]}
    summary = {k: {"runs": len(v), "with_later_defect": sum(r["defects"] > 0 for r in v)} for k, v in groups.items()}
    both = [{"run": r["file"], "recovery_rounds": r["recovery_rounds"], "defects": r["defects"]}
            for r in groups["with a repair"] if r["defects"] > 0]
    return {"groups": summary, "both": both, "not_comparable": len(runs) - len(known)}


def catches(runs):
    stage_catch = Counter()
    for r in runs:
        g = gate_map(r["gates"]) or {}
        for stage, verdict in g.items():
            if "changes-required" in verdict or verdict.lower().startswith("fail"):
                stage_catch[stage] += 1
    free_text = Counter()
    for r in runs:
        for rec in r["recoveries"]:
            m = re.match(r"\s*(review|qa|verif\w*|test\w*)", str(rec.get("evidence", "")), re.I)
            free_text[m.group(1).lower() if m else "stage not stated"] += 1
    later = [r for r in runs if r["defects"]]
    keys = {k for r in later for d in r["defect_items"] for k in d}
    return {"runs": len(runs), "gate_catches_by_stage": dict(stage_catch),
            "runs_with_gate_catch": sum(bool(r["gates"] and "changes-required" in json.dumps(r["gates"])) for r in runs),
            "recovery_rounds_total": sum(r["recovery_rounds"] or 0 for r in runs),
            "recovery_records": sum(len(r["recoveries"]) for r in runs),
            "recovery_evidence_free_text": dict(free_text),
            "runs_with_defect_after_completion": len(later),
            "defects_after_completion": sum(r["defects"] for r in later),
            "defect_fields_recorded": sorted(keys),
            "structured_check_field": bool(keys & {"caught_by", "found_by", "check", "stage"}),
            "verifier_named_in_text": [r["file"] for r in later
                                    if any(str(d.get("id")) in r["verification"] for d in r["defect_items"])]}


def collect(trace_dir):
    runs = [load_run(p, trace_dir) for p in sorted(trace_dir.glob("**/trace/run.yml"))]
    return {"trace_dir": str(trace_dir), "runs": len(runs), "overall": overall(runs),
            "models_by_task": models_by_task(runs), "repairs": repairs(runs), "catches": catches(runs)}, runs


# ---------- rendering ----------

def table(headers, rows, md):
    rows = [[str(c) for c in r] for r in rows]
    if md:
        return "\n".join(["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)] +
                         ["| " + " | ".join(r) + " |" for r in rows])
    widths = [max(len(x) for x in col) for col in zip(headers, *rows)]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip()  # noqa: E731
    return "\n".join([line(headers), line(["-" * w for w in widths])] + [line(r) for r in rows])


def render(stats, md):
    out, h = [], (lambda t: f"## {t}" if md else f"{t}\n{'=' * len(t)}")
    out += [f"# Run metrics: {stats['runs']} traces in {stats['trace_dir']}" if md
            else f"Run metrics: {stats['runs']} traces in {stats['trace_dir']}", ""]
    out += [h("Overall, per campaign and arm"), table(
        ["campaign", "arm", "runs", "worker launches", "tokens (measured)", "gates passed"],
        [[o["campaign"], o["arm"], o["runs"], fmt(o["launches"]),
          f"{fmt(o['tokens'])} ({o['tokens_runs']}/{o['runs']} runs reported)" if o["tokens"] is not None else NR,
          (f"{o['gates_passed']}/{o['gates_recorded']} runs with a structured record"
           + (f" ({o['runs'] - o['gates_recorded']} without)" if o["gates_recorded"] < o["runs"] else ""))
          if o["gates_recorded"] else NR] for o in stats["overall"]], md), ""]
    out += [h("Model choices by task type (idea 83)"),
            "Model is confounded with campaign and arm; this is cost and outcome per model, not a ranking.", ""]
    out += [table(["task", "model", "agents", "median tokens", "total tokens", "runs", "gate outcomes of those runs"],
                  [[m["task"], m["model"], m["agents"],
                    fmt(m["median_tokens"]) + ("" if m["agents_with_tokens"] == m["agents"] or m["median_tokens"] is None
                                               else f" ({m['agents_with_tokens']}/{m['agents']} agents)"),
                    fmt(m["total_tokens"]), m["runs"],
                    ", ".join(f"{v} {k}" for k, v in sorted(m["gate_outcomes"].items()))] for m in stats["models_by_task"]],
                  md), ""]
    rp = stats["repairs"]
    out += [h("Do repairs introduce new failures? (idea 81)"), table(
        ["runs", "n", "with a defect found after completion"],
        [[k, v["runs"], f"{v['with_later_defect']}/{v['runs']}"] for k, v in rp["groups"].items()], md)]
    both = rp["both"]
    out += ["", "Runs with both a repair and a later defect: " + (", ".join(
        f"{b['run']} ({b['recovery_rounds']} round(s), {b['defects']} defect(s))" for b in both) if both else "none"),
        "This is association in a small sample, not proof of cause: the groups differ in task and arm, and "
        f"a count this small cannot show a repair did or did not introduce a failure. Runs not comparable "
        f"(field not recorded): {rp['not_comparable']}.", ""]
    c = stats["catches"]
    stages = ", ".join(f"{k}: {v}" for k, v in sorted(c["gate_catches_by_stage"].items())) or "none"
    free = ", ".join(f"{k}: {v}" for k, v in sorted(c["recovery_evidence_free_text"].items())) or "none"
    out += [h("Which checks catch real defects? (idea 82)"),
            f"Caught at a gate (structured verdict says changes-required or fail): {c['runs_with_gate_catch']} of "
            f"{c['runs']} runs; by stage: {stages}.",
            "The `gates` field holds the final state after any repair, so a defect a gate caught and a repair fixed "
            "usually reads as a pass there; the recovery records are the better evidence.",
            f"Repair rounds recorded: {c['recovery_rounds_total']}, with {c['recovery_records']} written recovery "
            f"record(s). Stage named in their free-text evidence (not a structured field): {free}.",
            f"Found after completion: {c['defects_after_completion']} defect(s) in {c['runs_with_defect_after_completion']} run(s)"
            + (f"; fields recorded per defect: {', '.join(c['defect_fields_recorded'])}." if c["defect_fields_recorded"] else "."),
            ("Runs whose own verification text already cites the defect id (so it was seen at a gate, not only afterwards): "
             + ", ".join(c["verifier_named_in_text"]) + ".") if c["verifier_named_in_text"] else "",
            ("The traces record which check caught a defect in a structured field." if c["structured_check_field"] else
             "The traces do not record which check caught a defect in a structured field, so this is a stage-level "
             "tally only (gate versus after completion); per-check effectiveness is " + NR + "."), ""]
    return "\n".join(x for x in out if x is not None)


def main():
    ap = argparse.ArgumentParser(description="Aggregate benchmark traces.")
    ap.add_argument("trace_dir", nargs="?", type=Path, default=Path("evals/benchmark-runs"),
                    help="directory holding **/trace/run.yml (default evals/benchmark-runs)")
    ap.add_argument("--json", action="store_true", help="print JSON")
    ap.add_argument("--markdown", action="store_true", help="print markdown tables")
    args = ap.parse_args()
    if not args.trace_dir.is_dir():
        sys.exit(f"error: {args.trace_dir} is not a directory")
    stats, _ = collect(args.trace_dir)
    if not stats["runs"]:
        sys.exit(f"error: no trace/run.yml under {args.trace_dir}")
    print(json.dumps(stats, indent=2) if args.json else render(stats, args.markdown))


if __name__ == "__main__":
    main()
